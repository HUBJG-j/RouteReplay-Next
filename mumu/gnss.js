'use strict';

const renderer = Process.getModuleByName('libRenderer.dll');
const ggaFormat = renderer.base.add(0xbf2950);
const rmcFormat = renderer.base.add(0xbf29a0);
let fix = null;
let reported = 0;
let orientation = false;
let heading = null;

function headingAt(now) {
    if (!heading) return { angle: 0, rate: 0 };
    const x = Math.max(0, Math.min(1, (now - heading.started) / 400));
    const fraction = (1 - Math.cos(Math.PI * x)) / 2;
    const degreesPerSecond = x > 0 && x < 1 ? heading.delta * Math.PI * Math.sin(Math.PI*x) / 0.8 : 0;
    return { angle: (heading.from + heading.delta*fraction + 720) % 360,
        rate: degreesPerSecond * Math.PI / 180 };
}

function updateHeading(bearing) {
    const now = Date.now();
    const from = heading ? headingAt(now).angle : bearing;
    const delta = ((bearing - from + 540) % 360) - 180;
    heading = { from, delta, started: now };
}

function coordinate(value, degreeDigits) {
    const scaledMinutes = Math.round(Math.abs(value) * 60 * 1e8);
    const degrees = Math.floor(scaledMinutes / (60 * 1e8));
    const minutes = ((scaledMinutes - degrees * 60 * 1e8) / 1e8).toFixed(8);
    return String(degrees).padStart(degreeDigits, '0') + minutes.padStart(11, '0');
}

rpc.exports = {
    modulePath() { return renderer.path; },
    beginOrientation() {
        if (!renderer.base.add(0xbf84f8).readCString().startsWith('orientation:%g:%g:%g'))
            throw new Error('The MuMu orientation format has changed.');
        heading = null;
        orientation = true;
    },
    setFix(sequence, latitude, longitude, speed, bearing) {
        if (orientation) updateHeading(bearing);
        fix = {
            sequence,
            latitude: coordinate(latitude, 2),
            ns: latitude < 0 ? 'S' : 'N',
            longitude: coordinate(longitude, 3),
            ew: longitude < 0 ? 'W' : 'E',
            speed: speed.toFixed(4),
            bearing: (bearing % 360).toFixed(4)
        };
    },
    clear() { fix = null; orientation = false; heading = null; }
};

if (!ggaFormat.readCString().startsWith('$GPGGA,') || !rmcFormat.readCString().startsWith('$GPRMC,')) {
    throw new Error('MuMu GNSS format changed');
}

Interceptor.attach(renderer.base.add(0xefae0), {
    onEnter(args) {
        if (!fix) return;
        if (args[1].equals(rmcFormat) || args[1].equals(ggaFormat)) {
            this.buffer = args[0];
            this.rmc = args[1].equals(rmcFormat);
            this.point = fix;
        }
    },
    onLeave() {
        if (!this.buffer) return;
        const point = this.point;
        const fields = this.buffer.readCString().split('*')[0].split(',');
        const first = this.rmc ? 3 : 2;
        if (fields.length < (this.rmc ? 13 : 12)) return;
        fields[first] = point.latitude;
        fields[first + 1] = point.ns;
        fields[first + 2] = point.longitude;
        fields[first + 3] = point.ew;
        if (this.rmc) {
            // This MuMu build reads this vendor-specific RMC field in m/s.
            fields[7] = point.speed;
            fields[8] = orientation ? headingAt(Date.now()).angle.toFixed(4) : point.bearing;
            fields[9] = '5.00000';
        }
        const body = fields.join(',');
        let checksum = 0;
        for (let i = 1; i < body.length; i++) checksum ^= body.charCodeAt(i);
        const result = body + '*' + checksum.toString(16).toUpperCase().padStart(2, '0');
        if (result.length >= 256) return;
        this.buffer.writeUtf8String(result);
        if (this.rmc && point.sequence > reported) {
            reported = point.sequence;
            send({ emitted: point.sequence });
        }
    }
});

// Verified serializer ABI for the fingerprinted MuMu 6.8.14 / 6.8.19 / 6.8.21 / 6.8.23 / 6.8.25 renderer:
// int serialize(int sensorId, const char* format, char* output), output capacity 128.
// Replacing only the serialized output leaves the original sensor state intact.
Interceptor.attach(renderer.base.add(0x13a890), {
    onEnter(args) {
        if (!orientation || !fix || !heading) return;
        const id = args[0].toInt32();
        if (id < 0 || id > 3) return;
        const format = args[1].readCString(127);
        const prefix = format.split(':')[0];
        const allowed = [['acceleration'], ['gyroscope'], ['magnetic', 'magnetic-field'], ['orientation']];
        if (!allowed[id].includes(prefix) || !format.includes('%g:%g:%g')) return;
        this.sensor = id;
        this.prefix = prefix;
        this.output = args[2];
    },
    onLeave(result) {
        if (!this.output || !orientation || !fix || !heading) return;
        const state = headingAt(Date.now());
        const angle = state.angle * Math.PI / 180;
        const values = [
            [0, 0, 9.80665],
            [0, 0, -state.rate],
            [-30*Math.sin(angle), 30*Math.cos(angle), -40],
            [state.angle, 0, 0]
        ][this.sensor];
        const text = this.prefix + ':' + values.map(v => v.toFixed(7)).join(':');
        if (text.length >= 128 || result.toInt32() < 0) return;
        this.output.writeUtf8String(text);
        result.replace(text.length);
    }
});

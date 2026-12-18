import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import socket
import subprocess
import threading
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation import AdbUI, ExerciseFlow, FlowError, connection_cancelled
from vm_process import verified_log_pid

import frida


PORT = 17331
GUEST_PORT = 17331
WAIT_KEEPALIVE_SECONDS = 3.0
RENDERER_BUILDS = json.loads(Path(__file__).with_name("renderer-builds.json").read_text(encoding="utf-8"))["builds"]


def invoke(*args, timeout=4):
    result = subprocess.run(
        [str(arg) for arg in args], capture_output=True, encoding="utf-8",
        errors="replace", timeout=timeout, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return result.stdout.strip()


def locate_vm(mumu, index):
    cli = mumu / "nx_main" / "mumu-cli.exe"
    info = json.loads(invoke(cli, "info", "--vmindex", index))
    if info.get("android_version") != "12.0" or not info.get("is_android_started"):
        raise RuntimeError(f"Run MuMu Android 12 instance {index} first.")
    if info.get("adb_host_ip") != "127.0.0.1":
        raise RuntimeError("The MuMu ADB endpoint is not local.")
    try:
        listing = invoke(
            "powershell.exe", "-NoProfile", "-Command",
            "Get-CimInstance Win32_Process -Filter \"Name='MuMuVMMHeadless.exe'\" | "
            "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress",
        )
    except (OSError,subprocess.SubprocessError):
        listing = ''
    processes = json.loads(listing) if listing else []
    if isinstance(processes, dict):
        processes = [processes]
    instance = f"MuMuPlayer-12.0-{index}"
    pids = [
        p["ProcessId"] for p in processes
        if re.search(r'--comment\s+"?' + re.escape(instance) + r'"?(?=\s|$)', p.get("CommandLine") or "")
    ]
    if not pids:
        pids=[verified_log_pid(mumu,instance,invoke)]
        print('VM process verified through its UUID, log and live process creation time (WMI unavailable).',flush=True)
    if len(pids) != 1:
        raise RuntimeError(f"Could not identify the running process for {instance}.")
    return cli, f"127.0.0.1:{int(info['adb_port'])}", pids[0], instance


def send_position(cli, index, latitude, longitude, attempts=2, timeout=2.0):
    last_error = None
    for attempt in range(attempts):
        try:
            response = json.loads(invoke(
                cli, "control", "--vmindex", index, "tool", "location",
                "--latitude", f"{latitude:.9f}", "--longitude", f"{longitude:.9f}", timeout=timeout,
            ))
            if response.get("errcode") == 0:
                return
            last_error = RuntimeError(f"MuMu location command reported {response!r}")
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError, ValueError, OSError) as exc:
            last_error = exc
        if attempt + 1 < attempts:
            time.sleep(.1)
    raise RuntimeError(f"MuMu location command failed: {last_error}")


class PositionUpdater:
    """One coalescing worker keeps slow/hung mumu-cli location calls off the ACK loop."""

    def __init__(self, cli, index):
        self.cli, self.index = cli, index
        self.condition = threading.Condition()
        self.pending = None
        self.closed = False
        self.thread = threading.Thread(target=self.run, name="route-position-updater", daemon=True)
        self.thread.start()

    def submit(self, latitude, longitude):
        with self.condition:
            self.pending = (latitude, longitude)
            self.condition.notify()

    def close(self):
        with self.condition:
            self.closed = True
            self.pending = None
            self.condition.notify_all()
        self.thread.join(timeout=3.0)

    def run(self):
        while True:
            with self.condition:
                while self.pending is None and not self.closed:
                    self.condition.wait()
                if self.closed:
                    return
                target = self.pending
                self.pending = None
            try:
                send_position(self.cli, self.index, target[0], target[1], attempts=1, timeout=2.0)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print(f"Position update warning: {exc}", flush=True)
                with self.condition:
                    if self.pending is None and not self.closed:
                        self.pending = target
                    self.condition.wait(timeout=.2)


def previous_position(path):
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))["history"][0]
        return float(previous["latitude"]), float(previous["longitude"])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None


def ensure_reverse(adb, serial):
    try:
        bindings = invoke(adb, "-s", serial, "reverse", "--list")
    except subprocess.CalledProcessError:
        invoke(adb, "connect", serial)
        bindings = invoke(adb, "-s", serial, "reverse", "--list")
    ports = f"tcp:{GUEST_PORT}"
    rows = [entry.split() for entry in bindings.splitlines()]
    matches = [row for row in rows if len(row) == 3 and row[1] == ports]
    if matches:
        if matches[0][2] != f"tcp:{PORT}":
            raise RuntimeError(f"Android port {PORT} is already assigned.")
        return
    invoke(adb, "-s", serial, "reverse", "--no-rebind", ports, f"tcp:{PORT}")


def parse_fix(line):
    fields = line.split()
    if len(fields) != 5 or fields[0] != "FIX":
        raise ValueError("Expected one FIX record.")
    lat, lon, speed, bearing = map(float, fields[1:])
    if not all(math.isfinite(value) for value in (lat, lon, speed, bearing)):
        raise ValueError("Non-finite fix values.")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 <= speed <= 28 and 0 <= bearing <= 360):
        raise ValueError("Fix values out of range.")
    return lat, lon, speed, bearing


class GpsRelay:
    def __init__(self, script, cli, index, stop_file=None, adb=None, serial=None, compat_ready_file=None):
        self.script = script
        self.cli = cli
        self.index = index
        self.stop_file = stop_file
        self.adb, self.serial, self.compat_ready_file = adb, serial, compat_ready_file
        self.sequence = 0
        self.emitted = 0
        self.changed = threading.Event()
        self.updater = None
        self.missed = 0
        self.script.on("message", self.on_message)

    def on_message(self, message, _data):
        if message["type"] == "send":
            self.emitted = message["payload"]["emitted"]
            self.changed.set()
        elif message["type"] == "error":
            print(message.get("stack", message), flush=True)

    def wait_emitted(self, timeout):
        deadline = time.monotonic()+timeout
        while self.emitted < self.sequence and time.monotonic() < deadline:
            self.changed.wait(min(.15, max(0, deadline-time.monotonic())))
            self.changed.clear()
        return self.emitted >= self.sequence

    def forward(self, fix, ack=None):
        self.sequence += 1
        self.changed.clear()
        self.script.exports_sync.set_fix(self.sequence, *fix)
        if ack is not None:
            # ACK immediately: RouteReplay's next expectAck deadline is 4.5s.
            ack()
        if self.updater is not None:
            self.updater.submit(fix[0], fix[1])
        else:
            send_position(self.cli, self.index, fix[0], fix[1])
        if ack is not None:
            if self.wait_emitted(1.0):
                self.missed = 0
            else:
                self.missed += 1
                if self.missed >= 8:
                    raise RuntimeError(f"GNSS emitted no fix for {self.missed} consecutive route positions.")
            return
        if not self.wait_emitted(getattr(self, '_forward_wait', 2.0)):
            raise RuntimeError(f"GNSS did not emit fix {self.sequence}.")

    def replay(self, connection, location_file):
        baseline = previous_position(location_file)
        connection.settimeout(12)
        with connection.makefile("rb") as stream:
            greeting = stream.readline(128)
            fast = greeting in (b"ROUTE/4 AUTO 0 FAST\n", b"ROUTE/4 AUTO 1 FAST\n")
            automatic = fast or greeting in (b"ROUTE/3 AUTO 0\n", b"ROUTE/3 AUTO 1\n")
            if greeting not in (b"ROUTE/1\n", b"ROUTE/2 ORIENTATION\n") and not automatic:
                return
            updater = PositionUpdater(self.cli, self.index)
            self.updater = updater
            self.missed = 0
            send_lock = threading.Lock()
            last_phase = {'phase': None}
            keepalive = {'thread': None, 'stop': threading.Event()}
            def send_raw(data):
                with send_lock:
                    connection.sendall(data)
            def send_wait(phase):
                last_phase['phase'] = phase
                send_raw(("WAIT "+phase+"\n").encode("ascii"))
            def stop_keepalive():
                thread = keepalive['thread']
                if thread is not None:
                    keepalive['stop'].set()
                    thread.join(timeout=2.0)
                    keepalive['thread'] = None
            def start_keepalive():
                stop_keepalive()
                keepalive['stop'] = threading.Event()
                stop = keepalive['stop']
                def run():
                    while not stop.wait(WAIT_KEEPALIVE_SECONDS):
                        phase = last_phase['phase']
                        if phase:
                            try:
                                send_raw(("WAIT "+phase+"\n").encode("ascii"))
                            except OSError:
                                return
                thread = threading.Thread(target=run, name="route-wait-keepalive", daemon=True)
                keepalive['thread'] = thread
                thread.start()
            sent = 0
            moved = 0
            position_touched = False
            flow = None
            ui = None
            last_fix = None
            if automatic:
                ui = AdbUI(self.adb, self.serial, invoke, self.compat_ready_file, fast)
                flow = ExerciseFlow(ui, send_wait,
                                    lambda: connection_cancelled(connection, self.stop_file), self.compat_ready_file, fast=fast)
            try:
                if greeting in (b"ROUTE/2 ORIENTATION\n", b"ROUTE/3 AUTO 1\n", b"ROUTE/4 AUTO 1 FAST\n"):
                    self.script.exports_sync.begin_orientation()
                    print("Experimental orientation output enabled for this route", flush=True)
                send_raw(b"OK\n")
                print("Route started", flush=True)
                if automatic:
                    flow.check()
                    flow.require_compatibility()
                    prepare = stream.readline(128).decode("ascii").split()
                    if len(prepare) != 5 or prepare[0] != "PREPARE":
                        raise FlowError("AUTO_BAD_PREPARE")
                    try:
                        last_fix = parse_fix("FIX "+" ".join(prepare[1:]))
                    except ValueError as exc:
                        raise FlowError("AUTO_BAD_PREPARE") from exc
                    if last_fix[2] != 0:
                        raise FlowError("AUTO_BAD_PREPARE")
                    # RouteReplay's PREPARE read timeout is 20s; keep WAIT lines
                    # flowing while slow standard UI snapshots run.
                    last_phase['phase'] = 'OPEN_APP'
                    start_keepalive()
                    flow.preflight()
                    flow.progress("POSITION")
                    position_touched = True
                    self._forward_wait = 8.0
                    self.forward(last_fix)
                    sent += 1
                    settle = time.monotonic()+(.6 if fast else 3)
                    while time.monotonic() < settle:
                        flow.check()
                        flow.progress("POSITION")
                        time.sleep(.12 if fast else .5)
                    flow.start()
                    stop_keepalive()
                    send_raw(b"OK\n")
                while line := stream.readline(128):
                    if self.stop_file is not None and self.stop_file.exists():
                        break
                    if line == b"END\n":
                        if automatic:
                            if not moved:
                                raise FlowError("AUTO_NO_MOTION")
                            self._forward_wait = 5.0
                            try:
                                self.forward((last_fix[0], last_fix[1], 0, last_fix[3]))
                            except RuntimeError as exc:
                                print(f"Final position warning: {exc}", flush=True)
                            sent += 1
                            last_phase['phase'] = 'STOP'
                            start_keepalive()
                            flow.finish()
                            stop_keepalive()
                        send_raw(b"OK\n")
                        break
                    fix = parse_fix(line.decode("ascii"))
                    position_touched = True
                    self.forward(fix, ack=lambda: send_raw(b"OK\n"))
                    last_fix = fix
                    sent += 1
                    if fix[2] > 0:
                        moved += 1
            except FlowError as exc:
                stop_keepalive()
                print("Automation stopped: "+exc.code, flush=True)
                try:
                    send_raw(("ERR "+exc.code+"\n").encode("ascii"))
                except OSError:
                    pass
            finally:
                stop_keepalive()
                try:
                    self.script.exports_sync.clear()
                    retain_end_position = flow is not None and flow.may_have_started and not flow.finished
                    updater.close()
                    self.updater = None
                    if position_touched and baseline is not None and not retain_end_position:
                        try:
                            send_position(self.cli, self.index, *baseline, attempts=2, timeout=5.0)
                        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                            print(f"Position restore warning: {exc}", flush=True)
                    if retain_end_position:
                        print("Automatic finish not confirmed. Last position retained; inspect the sports app manually. No confirmation will be retried.", flush=True)
                finally:
                    if ui is not None:
                        ui.close()
                print(f"Route closed, {sent} route fixes, {self.emitted} GNSS fixes emitted", flush=True)

def main():
    global PORT
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Local GNSS route relay for the MuMu Android 12 test instance")
    parser.add_argument("--mumu-home", required=True, type=Path)
    parser.add_argument("--index", type=int, default=2)
    parser.add_argument("--stop-file", type=Path)
    parser.add_argument("--compat-ready-file", type=Path)
    parser.add_argument("--port", type=int, default=17331)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise ValueError("Invalid host relay port")
    PORT=args.port
    root = args.mumu_home.resolve(strict=True)
    renderer = root / "nx_device" / "12.0" / "device" / "libRenderer.dll"
    fingerprint = hashlib.sha256(renderer.read_bytes()).hexdigest()
    if fingerprint not in RENDERER_BUILDS:
        raise RuntimeError("This MuMu GNSS build has not been verified. Relay was not loaded.")
    print(f"Verified renderer: {RENDERER_BUILDS[fingerprint]['version']}", flush=True)
    cli, serial, pid, instance = locate_vm(root, args.index)
    adb = root / "nx_main" / "adb.exe"
    invoke(adb, "connect", serial)
    if invoke(adb, "-s", serial, "shell", "getprop", "ro.build.version.release") != "12":
        raise RuntimeError("ADB did not resolve to Android 12.")
    location_file = root / "vms" / instance / "data" / "LocationData" / "LocationData.json"

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        server.bind(("127.0.0.1", PORT))
        server.listen(1)
        server.settimeout(3)
        try:
            session = frida.attach(pid)
        except frida.PermissionDeniedError as exc:
            raise RuntimeError('Windows 拒绝连接所选 MuMu 进程；尚未开始回放。请退出控制台后台，在 Windows 桌面重新打开 Start.cmd。若仍失败，请检查进程访问权限；此错误本身不能证明用户账户或管理员级别不同。') from exc
        detached = threading.Event()
        session.on("detached", lambda *_: detached.set())
        reverse_added = False
        cleanup_error = None
        try:
            script = session.create_script(Path(__file__).with_name("gnss.js").read_text(encoding="utf-8"))
            relay = GpsRelay(script, cli, args.index, args.stop_file, adb, serial, args.compat_ready_file)
            script.load()
            if Path(script.exports_sync.module_path()).resolve() != renderer.resolve():
                raise RuntimeError("The VM loaded a different GNSS module.")
            ensure_reverse(adb, serial)
            reverse_added = True
            print(f"Ready: {instance} / {serial} (Ctrl+C to stop)", flush=True)
            while not detached.is_set() and (args.stop_file is None or not args.stop_file.exists()):
                try:
                    connection, _peer = server.accept()
                except socket.timeout:
                    try:
                        ensure_reverse(adb, serial)
                    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                        print(f"Waiting for the MuMu connection: {exc}", flush=True)
                    continue
                with connection:
                    try:
                        relay.replay(connection, location_file)
                    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError,
                            frida.InvalidOperationError, frida.TransportError, frida.core.RPCException) as exc:
                        print(f"Route error: {exc}", flush=True)
            if detached.is_set():
                raise RuntimeError("The MuMu GNSS session disconnected. Stop replay and restart the launcher components.")
        except KeyboardInterrupt:
            pass
        finally:
            try:
                if reverse_added:
                    try:
                        invoke(adb, "-s", serial, "reverse", "--remove", f"tcp:{GUEST_PORT}")
                    except (OSError, subprocess.SubprocessError) as exc:
                        cleanup_error = exc
                        print(f"Cleanup incomplete: could not remove ADB reverse: {exc}", file=sys.stderr, flush=True)
            finally:
                if not session.is_detached:
                    session.detach()
        if cleanup_error is not None:
            raise RuntimeError("ADB reverse cleanup could not be confirmed.") from cleanup_error


if __name__ == "__main__":
    main()

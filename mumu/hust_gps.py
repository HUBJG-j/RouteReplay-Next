"""Enable GPS-only startup for the exercise map in the installed test copy."""

from pathlib import Path
import sys
import threading
import time
import json
import os
import subprocess

import frida

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fast_ui import UiBridge
from compat_transport import wait_for_server, process_identity, wait_for_target


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    pid, port = map(int, sys.argv[1:3])
    stop_file = Path(sys.argv[3]) if len(sys.argv)>3 and sys.argv[3] not in ("", "-") else None
    ready_file = Path(sys.argv[4]) if len(sys.argv)>4 and sys.argv[4] not in ("", "-") else None
    device = frida.get_device_manager().add_remote_device(f"127.0.0.1:{port}")
    # A PID alone does not prove the diagnostic server has begun listening.
    # Retry only the read-only handshake; the target attach below is still attempted once.
    try:
        wait_for_server(device,(frida.ServerNotRunningError,frida.TransportError))
    except (frida.ServerNotRunningError,frida.TransportError) as exc:
        print(f"ERROR:COMPAT_SERVER_NOT_READY: {exc}",file=sys.stderr,flush=True)
        return 22
    except Exception as exc:
        print(f"ERROR:COMPAT_SERVER_HANDSHAKE: {type(exc).__name__}: {exc}; no target attach attempted",file=sys.stderr,flush=True)
        return 22
    closed = threading.Event()
    print("Diagnostic server handshake ready.", flush=True)
    identity_reader=None
    if len(sys.argv)>5:
        adb,serial,expected=sys.argv[5:8]
        def identity_reader():
            result=subprocess.run([adb,'-s',serial,'shell',
                'cat /proc/sys/kernel/random/boot_id; cat /proc/'+str(pid)+'/stat'],
                capture_output=True,encoding='utf8',errors='replace',timeout=4,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),check=True)
            return process_identity(result.stdout,pid)
        try:
            wait_for_target(identity_reader,expected)
        except Exception as exc:
            print(f'ERROR:COMPAT_TARGET_CHANGED: {exc}; no attach attempted',file=sys.stderr,flush=True)
            return 24
        print('Target process lifetime stable; attempting one connection.',flush=True)
    closing = threading.Event()
    failed = threading.Event()
    ready = threading.Event()
    bridge = None
    ready_written = False

    def heartbeat():
        nonlocal ready_written
        if ready_file:
            if ready_written:
                os.utime(ready_file, None)
                return
            ready_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = ready_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(bridge.metadata) if bridge else str(pid), encoding="ascii")
            temporary.replace(ready_file)
            ready_written = True
    try:
        session = device.attach(pid)
    except frida.NotSupportedError as exc:
        code = 21 if "signal 9" in str(exc) else 22
        print(f"ERROR:COMPAT_ATTACH_FAILED pid={pid}: {exc}", file=sys.stderr, flush=True)
        report_target_after_failure(identity_reader,expected if identity_reader else None)
        return code
    except Exception as exc:
        print(f"ERROR:COMPAT_ATTACH_FAILED pid={pid}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        report_target_after_failure(identity_reader,expected if identity_reader else None)
        return 22

    def detached(reason, *_args):
        closed.set()
        if not closing.is_set() and not (stop_file and stop_file.exists()):
            failed.set()
            print(f"ERROR:COMPAT_DETACHED: {reason}", file=sys.stderr, flush=True)

    session.on("detached", detached)
    print("Target session attached; waiting for Java hooks.", flush=True)
    agent_name="hust_gps17.js" if int(frida.__version__.split('.')[0])>=17 else "hust_gps.js"
    try:
        bluetooth_compat=len(sys.argv)>8 and sys.argv[8]=='compat'
        source='globalThis.routeBluetoothCompat='+('true' if bluetooth_compat else 'false')+';\n'
        source+=Path(__file__).with_name(agent_name).read_text(encoding="utf-8")
        script = session.create_script(source)
        if bluetooth_compat:
            print('Bluetooth state and advertising callbacks simulated for this app process only; no physical radio, beacon or scan results provided.',flush=True)
    except Exception:
        session.detach()
        raise

    def report(message, _data):
        nonlocal bridge
        if message.get("payload", {}).get("ready"):
            if closing.is_set():
                return
            if ready_file and bridge is None:
                try:
                    bridge = UiBridge(script, pid)
                except OSError:
                    print("Fast UI bridge unavailable; standard snapshots remain available.", flush=True)
            try:
                heartbeat()
            except OSError as exc:
                failed.set()
                closed.set()
                print("ERROR:COMPAT_READY_FILE: "+str(exc), file=sys.stderr, flush=True)
                return
            ready.set()
            print("Ready: the Hua Zhong Da exercise page uses GPS-only startup (Ctrl+C to stop).", flush=True)
        elif message.get("payload", {}).get("mode"):
            print("Exercise page selected GPS-only startup.", flush=True)
        elif message["type"] == "error":
            print(message.get("stack") or message.get("description", "Unable to load exercise GPS setup"), flush=True)
            failed.set()
            closed.set()

    script.on("message", report)
    try:
        script.load()
        last_heartbeat = time.monotonic()
        while not closed.wait(.4):
            if stop_file is not None and stop_file.exists():
                break
            if ready.is_set() and time.monotonic()-last_heartbeat >= 1:
                heartbeat()
                last_heartbeat = time.monotonic()
    except KeyboardInterrupt:
        pass
    finally:
        closing.set()
        if ready_file:
            ready_file.unlink(missing_ok=True)
        if bridge is not None:
            bridge.close()
        if not session.is_detached:
            session.detach()
    return 23 if failed.is_set() else 0


def report_target_after_failure(reader, expected):
    if reader is None:
        return
    try:
        status='same process still alive' if reader()==expected else 'process lifetime changed'
    except Exception:
        status='process identity unavailable; termination cause not established'
    print('ERROR:COMPAT_TARGET_AFTER_FAILURE: '+status,file=sys.stderr,flush=True)


if __name__ == "__main__":
    sys.exit(main())

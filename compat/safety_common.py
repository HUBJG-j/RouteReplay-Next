"""Safe ADB transport and instance guards for the Android 15 startup-only test.

This module never starts, restarts or kills an ADB server. It reads the
already-running server protocol from 127.0.0.1:5037 with a raw host:version
request, then selects a local adb client whose wire protocol matches. Every
command is pinned to -P 5037 and the exact serial.

Mutations are allowed on the tested 36/36 path, or on 41/41 only when the
client is exactly MuMu's bundled adb (nx_main/adb.exe) advertising 1.0.41.
The 41/41 path is protocol-compatible but not device-validated here.

Scope: only the blank MuMu instance created for this task
(created_timestamp 1796441812482041, Android 15.0, adb_port 16608).
"""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

try:
    import msvcrt
except ImportError:  # pragma: no cover - the tested host is Windows
    msvcrt = None

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parent
LOCK_FILE = ROOT / '.startup-compat.lock'
SERIAL = '127.0.0.1:16608'
ADB_SERVER_HOST = '127.0.0.1'
ADB_SERVER_PORT = 5037
INSTANCE_INDEX = '7'
EXPECTED_CREATED = 1796441812482041
EXPECTED_ANDROID = '15.0'
EXPECTED_ADB_PORT = 16608
PACKAGE = 'net.crigh.hzkjsport'
CREATE_NO_WINDOW = 0x08000000
TESTED_ADB_PROTOCOL = 36
OFFICIAL_ADB41_PROTOCOL = 41
ALLOW_UNVERIFIED_TRANSPORT = False
_PROBE_PORT = 65533
_DROP_ENV_EXACT = {'ANDROID_SERIAL', 'ANDROID_ADB_SERVER_PORT'}
_DROP_ENV_PREFIX = 'ADB_'
_CLIENT_CACHE = {}
_MUMU_HOME = None


class SafetyError(RuntimeError):
    """A preflight or ADB safety check failed; callers must stop."""


class LockBusy(SafetyError):
    """Another compatibility process currently owns the shared lock."""


def clean_env(extra=None):
    """Return the current environment without ADB routing overrides."""
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in _DROP_ENV_EXACT
           and not key.upper().startswith(_DROP_ENV_PREFIX)}
    if extra:
        for key, value in extra.items():
            key = str(key)
            if (key.upper() not in _DROP_ENV_EXACT
                    and not key.upper().startswith(_DROP_ENV_PREFIX)):
                env[key] = str(value)
    return env


def run(*parts, check=True, timeout=25, env=None):
    """Run one command with a sanitised environment and hidden console."""
    result = subprocess.run(
        [str(part) for part in parts], capture_output=True,
        encoding='utf8', errors='replace', timeout=timeout,
        creationflags=CREATE_NO_WINDOW, env=clean_env(env))
    text = (result.stdout + result.stderr).strip()
    if check and result.returncode:
        raise SafetyError(text or f'command exited {result.returncode}: {parts[0]}')
    return text


def mumu_home_candidates():
    """Yield plausible MuMu installation roots without hard-coding one drive."""
    values = []
    for key in ('ROUTE_MUMU_HOME', 'MUMU_HOME'):
        value = os.environ.get(key)
        if value:
            values.append(Path(value))
    local_appdata = os.environ.get('LOCALAPPDATA')
    if local_appdata:
        saved_home = Path(local_appdata) / 'RouteReplay' / 'mumu-path.txt'
        try:
            if saved_home.is_file():
                saved_text = saved_home.read_text('utf8', errors='replace').strip()
                if saved_text:
                    values.append(Path(saved_text))
        except OSError:
            pass
    for drive in 'CDEFGH':
        values.append(Path(f'{drive}:/Program Files/Netease/MuMu'))
        values.append(Path(f'{drive}:/Netease/MuMu'))
    found = shutil.which('mumu-cli.exe')
    if found:
        values.append(Path(found).resolve().parent.parent)
    seen = set()
    for value in values:
        key = str(value).casefold()
        if key not in seen:
            seen.add(key)
            yield value


def mumu_home():
    """Return the MuMu installation root that contains nx_main/mumu-cli.exe."""
    global _MUMU_HOME
    if _MUMU_HOME is not None:
        return _MUMU_HOME
    for candidate in mumu_home_candidates():
        if (candidate / 'nx_main' / 'mumu-cli.exe').is_file():
            _MUMU_HOME = candidate
            return candidate
    raise SafetyError(
        'MuMu installation not found (nx_main/mumu-cli.exe). '
        'Set ROUTE_MUMU_HOME to the MuMu root. No ADB server was changed.')


def mumu_cli():
    return mumu_home() / 'nx_main' / 'mumu-cli.exe'


def adb_candidates():
    """Yield local adb clients that may match the already-running server."""
    values = []
    for key in ('ROUTE_ADB', 'ADB_EXE'):
        value = os.environ.get(key)
        if value:
            values.append(Path(value))
    try:
        values.append(mumu_home() / 'nx_main' / 'adb.exe')
    except SafetyError:
        pass
    for name in ('adb.exe', 'nox_adb.exe'):
        found = shutil.which(name)
        if found:
            values.append(Path(found))
    for value in ('F:/Program Files/Nox/bin/nox_adb.exe',
                  'C:/Program Files/Nox/bin/nox_adb.exe'):
        values.append(Path(value))
    seen = set()
    for value in values:
        if not value.is_file():
            continue
        key = str(value.resolve()).casefold()
        if key not in seen:
            seen.add(key)
            yield value.resolve()


def _recv_exact(sock, count):
    data = b''
    while len(data) < count:
        block = sock.recv(count - len(data))
        if not block:
            raise SafetyError('ADB server closed the connection early')
        data += block
    return data


def _smart_socket(payload, timeout=8):
    """Send one ADB smart-socket request without starting a server."""
    try:
        sock = socket.create_connection(
            (ADB_SERVER_HOST, ADB_SERVER_PORT), timeout=timeout)
    except OSError as error:
        raise SafetyError(
            f'ADB server {ADB_SERVER_HOST}:{ADB_SERVER_PORT} is not reachable '
            f'({error}); this module never starts or restarts it. Open the '
            'MuMu console or an existing adb tool first.') from None
    with sock:
        sock.sendall(f'{len(payload):04x}'.encode('ascii') + payload)
        head = _recv_exact(sock, 4)
        if head in (b'OKAY', b'FAIL'):
            length = int(_recv_exact(sock, 4), 16)
            return head, (_recv_exact(sock, length) if length else b'')
        raise SafetyError('Unexpected ADB server response: ' + repr(head))


def adb_server_version():
    """Read the running server protocol; never starts or replaces a server."""
    status, body = _smart_socket(b'host:version', timeout=3)
    if status != b'OKAY':
        raise SafetyError(
            'ADB server version query failed: '
            + body.decode('utf8', 'replace'))
    try:
        return int(body.decode('ascii'), 16)
    except (UnicodeDecodeError, ValueError):
        raise SafetyError(
            'ADB server returned an invalid version: ' + repr(body)) from None


def _parse_adb_protocol(text, source):
    """Parse the legacy "Android Debug Bridge version 1.0.N" wire protocol."""
    match = re.search(
        r'Android Debug Bridge version\s+([0-9]+(?:\.[0-9]+)*)', text)
    if not match:
        raise SafetyError(
            f'Could not read the adb wire protocol from {source}: '
            + text[:300])
    advertised = match.group(1)
    parts = advertised.split('.')
    if len(parts) < 3:
        raise SafetyError(
            f'adb client {source} advertised an incomplete version '
            f'{advertised!r}; refusing because compatibility is unverified.')
    return int(parts[-1])


def _read_adb_client(path):
    """Read one client protocol/version on an unused port; 5037 untouched."""
    key = str(path).casefold()
    if key in _CLIENT_CACHE:
        return _CLIENT_CACHE[key]
    text = run(path, '-P', str(_PROBE_PORT), 'version', timeout=15)
    protocol = _parse_adb_protocol(text, str(path))
    match = re.search(
        r'Android Debug Bridge version\s+([0-9]+(?:\.[0-9]+)*)', text)
    info = {'protocol': protocol,
            'version': match.group(1) if match else ''}
    _CLIENT_CACHE[key] = info
    return info


def adb_client_protocol(path):
    return _read_adb_client(path)['protocol']


def resolve_transport():
    """Match the running server to a local client; never mutate the server.

    Mutations are permitted on tested 36/36, or on 41/41 only when the
    selected client is MuMu's bundled adb advertising 1.0.41. The 41/41
    path is protocol-compatible but not device-validated here.
    """
    server = adb_server_version()
    try:
        mumu_adb = str((mumu_home() / 'nx_main' / 'adb.exe').resolve())
    except SafetyError:
        mumu_adb = ''
    clients = []
    failures = []
    for path in adb_candidates():
        try:
            info = _read_adb_client(path)
            clients.append({
                'path': str(path),
                'name': path.name,
                'protocol': info['protocol'],
                'version': info['version'],
                'official_mumu': bool(
                    mumu_adb and str(path).casefold() == mumu_adb.casefold()),
            })
        except (SafetyError, OSError, subprocess.SubprocessError) as error:
            failures.append(f'{path}: {error}')
    matches = [client for client in clients if client['protocol'] == server]
    if not matches:
        detail = '; '.join(failures) if failures else 'no local adb client found'
        raise SafetyError(
            f'The running ADB server is protocol {server}, but no local adb '
            f'client matches it. This module never starts, restarts or kills a '
            f'server. Candidates: {detail}')
    official41 = [client for client in matches
                  if server == OFFICIAL_ADB41_PROTOCOL
                  and client['version'] == '1.0.41'
                  and client['official_mumu']]
    if official41:
        chosen = sorted(official41, key=lambda item: item['path'])[0]
        verified = True
        mode = 'official-mumu-adb41'
    else:
        matches.sort(key=lambda item: (
            item['protocol'] != TESTED_ADB_PROTOCOL,
            'nox' not in item['name'].lower(),
            item['path']))
        chosen = matches[0]
        verified = (server == TESTED_ADB_PROTOCOL
                    and chosen['protocol'] == TESTED_ADB_PROTOCOL)
        mode = 'tested-36' if verified else 'read-only'
    return {
        'server_protocol': server,
        'server': server,
        'client_protocol': chosen['protocol'],
        'client_path': chosen['path'],
        'client_name': chosen['name'],
        'client_version': chosen['version'],
        'official_mumu_client': chosen['official_mumu'],
        'path': chosen['path'],
        'verified': verified,
        'mutation_allowed': verified,
        'transport_mode': mode,
        'device_validated': mode == 'tested-36',
        'tested_protocol': TESTED_ADB_PROTOCOL,
        'official_41_protocol': OFFICIAL_ADB41_PROTOCOL,
        'endpoint': f'{ADB_SERVER_HOST}:{ADB_SERVER_PORT}',
        'serial': SERIAL,
    }


def ensure_adb_server():
    """Start a verified local ADB server ONLY when 127.0.0.1:5037 is closed.

    Existing ADB servers are never killed, restarted or replaced.
    """
    try:
        with socket.create_connection(
                (ADB_SERVER_HOST, ADB_SERVER_PORT), timeout=3):
            return False
    except ConnectionRefusedError:
        pass
    except OSError:
        return False
    try:
        mumu_adb = str((mumu_home() / 'nx_main' / 'adb.exe').resolve())
    except SafetyError:
        mumu_adb = ''
    verified_clients = []
    for path in adb_candidates():
        try:
            info = _read_adb_client(path)
        except (SafetyError, OSError, subprocess.SubprocessError):
            continue
        official_mumu = bool(
            mumu_adb and str(path).casefold() == mumu_adb.casefold())
        if info['protocol'] == TESTED_ADB_PROTOCOL:
            verified_clients.append((0, 'nox' not in path.name.lower(), str(path)))
        elif (info['protocol'] == OFFICIAL_ADB41_PROTOCOL
              and info['version'] == '1.0.41'
              and official_mumu):
            verified_clients.append((1, False, str(path)))
    if not verified_clients:
        raise SafetyError(
            f'No ADB server is running on {ADB_SERVER_HOST}:{ADB_SERVER_PORT}, '
            'and no verified local adb client (36 or official MuMu 1.0.41) '
            'was found to start one.')
    verified_clients.sort()
    chosen_path = verified_clients[0][2]
    run(chosen_path, '-P', str(ADB_SERVER_PORT), 'start-server', timeout=20)
    adb_server_version()
    return True


def preflight(require_verified=True):
    """Resolve the transport and require a mutation-safe ADB path."""
    transport = resolve_transport()
    if require_verified and not transport['verified']:
        raise SafetyError(
            'ADB server/client protocol is %s/%s (client=%s, version=%s, '
            'official_mumu=%s). apply/rollback allows only the tested %s/%s '
            'path, or the local MuMu bundled adb 1.0.41 with server %s/%s. '
            'The 41/41 path is protocol-compatible but not device-validated '
            'here. No server was changed.' % (
                transport['server_protocol'], transport['client_protocol'],
                transport['client_name'],
                transport['client_version'] or 'unknown',
                transport['official_mumu_client'], TESTED_ADB_PROTOCOL,
                TESTED_ADB_PROTOCOL, OFFICIAL_ADB41_PROTOCOL,
                OFFICIAL_ADB41_PROTOCOL))
    return {'transport': transport, 'serial': SERIAL}


def run_adb(*parts, serial=SERIAL, check=True, timeout=25, env=None):
    """Run adb after re-probing the server; never starts a replacement server."""
    transport = resolve_transport()
    command = [transport['path'], '-P', str(ADB_SERVER_PORT)]
    if serial:
        command += ['-s', str(serial)]
    command += [str(part) for part in parts]
    return run(*command, check=check, timeout=timeout, env=env)


def reconnect(serial=SERIAL, timeout=8):
    """Reconnect the exact serial through the existing server."""
    payload = f'host:connect:{serial}'.encode('ascii')
    status, body = _smart_socket(payload, timeout=timeout)
    text = body.decode('utf8', 'replace')
    if status != b'OKAY' or 'unable to connect' in text.lower():
        raise SafetyError(f'ADB connect to {serial} failed: {text or status!r}')
    return text


def shell_identity(serial=SERIAL):
    return run_adb('shell', 'id', serial=serial, check=False, timeout=8).strip()


def set_adb_root(enabled, serial=SERIAL, timeout=40):
    """Switch adbd root state and wait for the requested identity."""
    wanted = 'uid=0' if enabled else 'uid=2000'
    try:
        run_adb('root' if enabled else 'unroot', serial=serial,
                check=False, timeout=15)
    except subprocess.TimeoutExpired:
        pass
    deadline = time.monotonic() + timeout
    last = ''
    while time.monotonic() < deadline:
        try:
            reconnect(serial)
            last = shell_identity(serial)
        except (SafetyError, subprocess.TimeoutExpired, OSError) as error:
            last = f'<{error}>'
        if last.startswith(wanted):
            return last
        time.sleep(1)
    raise SafetyError(
        f'adbd did not switch to {wanted} within {timeout}s '
        f'(last identity: {last})')


def sha256(path, serial=SERIAL, timeout=25):
    """Return the device-side SHA-256 of one path, failing closed."""
    text = run_adb('shell', 'sha256sum', path, serial=serial,
                   check=False, timeout=timeout)
    fields = text.split()
    token = fields[0] if fields else ''
    if len(token) != 64 or any(char not in '0123456789abcdef' for char in token):
        raise SafetyError(f'Could not hash {path} on the device: {text[:300]}')
    return token


def _unescape_mountinfo(field):
    return (field.replace('\\040', ' ').replace('\\011', '\t')
            .replace('\\012', '\n').replace('\\134', '\\'))


def _find_mount(mountinfo, path):
    target = str(path).rstrip('/') or '/'
    best = None
    for line in mountinfo.splitlines():
        fields = line.split()
        try:
            separator = fields.index('-')
        except ValueError:
            continue
        if len(fields) <= separator + 3:
            continue
        mount_point = _unescape_mountinfo(fields[4])
        if not (target == mount_point
                or target.startswith(mount_point.rstrip('/') + '/')):
            continue
        if best is None or len(mount_point) >= len(best['mount_point']):
            best = {
                'mount_point': mount_point,
                'options': fields[5].split(','),
                'fstype': fields[separator + 1],
                'source': fields[separator + 2],
                'super_options': fields[separator + 3].split(','),
            }
    if best is None:
        raise SafetyError(
            f'Could not find a mount containing {path} in /proc/self/mountinfo')
    return best


def mount_allows_exec(info):
    options = set(info['options']) | set(info['super_options'])
    return 'noexec' not in options


def mount_info(path, serial=SERIAL, timeout=15):
    text = run_adb('shell', 'cat', '/proc/self/mountinfo',
                   serial=serial, timeout=timeout)
    return _find_mount(text, path)


def assert_exec_mount(path, serial=SERIAL, timeout=15):
    info = mount_info(path, serial=serial, timeout=timeout)
    if not mount_allows_exec(info):
        options = set(info['options']) | set(info['super_options'])
        raise SafetyError(
            f'{path} is on {info["mount_point"]} ({info["fstype"]}) mounted '
            f'noexec; the shim cannot dlopen the stock library from there. '
            f'Options: {",".join(sorted(options))}')
    return info


def read_instance_info():
    text = run(mumu_cli(), 'info', '--vmindex', INSTANCE_INDEX, timeout=20)
    try:
        info = json.loads(text)
    except ValueError:
        raise SafetyError('Could not parse mumu-cli info output: ' + text[:300])
    if info.get('error_code', 0) not in (0, '0'):
        raise SafetyError('mumu-cli info returned an error: ' + text[:300])
    return info


def assert_instance(info, require_running=True):
    """Enforce the exact instance-7 identity and, when asked, its endpoint."""
    try:
        created = int(info.get('created_timestamp'))
    except (TypeError, ValueError):
        raise SafetyError(
            'Instance guard failed: created_timestamp is missing or invalid. '
            'Refusing every other VM.') from None
    if created != EXPECTED_CREATED:
        raise SafetyError(
            f'Instance guard failed: created_timestamp={created}, expected '
            f'{EXPECTED_CREATED}. Refusing every other VM.')
    version = str(info.get('android_version'))
    if version != EXPECTED_ANDROID:
        raise SafetyError(
            f'Instance guard failed: Android {version}, expected '
            f'{EXPECTED_ANDROID}. Refusing every other VM.')
    running = bool(info.get('is_process_started')) and bool(info.get('is_android_started'))
    if require_running and not running:
        raise SafetyError(
            'Dedicated instance 7 is not running; start it explicitly and retry.')
    if running:
        if info.get('adb_host_ip') != '127.0.0.1':
            raise SafetyError(
                'Instance guard failed: ADB endpoint is not local ('
                + str(info.get('adb_host_ip')) + ').')
        try:
            port = int(info.get('adb_port'))
        except (TypeError, ValueError):
            port = 0
        if port != EXPECTED_ADB_PORT:
            raise SafetyError(
                f'Instance guard failed: adb_port={port}, expected '
                f'{EXPECTED_ADB_PORT}.')
    return info


def instance_view(info):
    return {
        'index': INSTANCE_INDEX,
        'name': info.get('name'),
        'created_timestamp': info.get('created_timestamp'),
        'android_version': info.get('android_version'),
        'running': bool(info.get('is_process_started')) and bool(info.get('is_android_started')),
        'adb_port': info.get('adb_port'),
        'adb_host_ip': info.get('adb_host_ip'),
    }


def start_instance():
    """Start only the dedicated instance 7 and wait for a usable adb shell."""
    ensure_adb_server()
    info = read_instance_info()
    assert_instance(info, require_running=False)
    if bool(info.get('is_process_started')) and bool(info.get('is_android_started')):
        assert_instance(info, require_running=True)
        return info
    run(mumu_cli(), 'control', '--vmindex', INSTANCE_INDEX, 'launch', timeout=45)
    deadline = time.monotonic() + 180
    last = ''
    while time.monotonic() < deadline:
        info = read_instance_info()
        if (bool(info.get('is_process_started'))
                and bool(info.get('is_android_started'))):
            try:
                assert_instance(info, require_running=True)
                reconnect()
                run_adb('wait-for-device', serial=SERIAL, timeout=120)
                break
            except (SafetyError, subprocess.TimeoutExpired, OSError) as error:
                last = str(error)
        time.sleep(2)
    else:
        raise SafetyError(
            'Instance 7 did not become adb-reachable within 180s: ' + last)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        boot = run_adb('shell', 'getprop', 'sys.boot_completed',
                       check=False, timeout=8).strip()
        if boot == '1':
            info = read_instance_info()
            assert_instance(info, require_running=True)
            return info
        time.sleep(2)
    raise SafetyError('Instance 7 boot did not complete within 180s.')


def app_pids(serial=SERIAL):
    text = run_adb('shell', 'pidof', PACKAGE, serial=serial,
                   check=False, timeout=8).strip()
    return [int(token) for token in text.split() if token.isdigit()]


def top_activity(serial=SERIAL):
    text = run_adb('shell', 'dumpsys', 'activity', 'activities',
                   serial=serial, check=False, timeout=15)
    fallback = ''
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('topResumedActivity='):
            marker = stripped.find(PACKAGE + '/')
            if marker >= 0:
                return stripped[marker:].split()[0].rstrip('}')
        elif stripped.startswith('ResumedActivity:') and not fallback:
            marker = stripped.find(PACKAGE + '/')
            if marker >= 0:
                fallback = stripped[marker:].split()[0].rstrip('}')
    return fallback


def zygote_maps(serial=SERIAL):
    pids = run_adb('shell', 'pidof', 'zygote64', serial=serial,
                   check=False, timeout=8).split()
    if not pids or not pids[0].isdigit():
        return ''
    return run_adb('shell', 'cat', '/proc/' + pids[0] + '/maps',
                   serial=serial, check=False, timeout=15)


def ctor_log(serial=SERIAL):
    return run_adb('logcat', '-d', '-v', 'threadtime', '-s',
                   'MuMuPtraceCompat:I', serial=serial,
                   check=False, timeout=20)


@contextmanager
def exclusive_test_lock(path=LOCK_FILE):
    """Hold a non-blocking, process-shared lock for one whole operation."""
    if msvcrt is None:
        raise SafetyError('The compatibility lock requires Windows (msvcrt)')
    path = Path(path)
    fd = None
    try:
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
        if os.fstat(fd).st_size == 0:
            os.write(fd, b'\0')
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            owner = ''
            try:
                os.lseek(fd, 1, os.SEEK_SET)
                owner = os.read(fd, 4096).decode('utf8', 'replace').strip()
            except OSError:
                pass
            raise LockBusy(
                f'another compatibility process holds {path.name}'
                + (f' ({owner})' if owner else '')) from None
        note = json.dumps({
            'pid': os.getpid(),
            'started': time.strftime('%Y-%m-%dT%H:%M:%S'),
            'argv': sys.argv[:6],
        }, ensure_ascii=False).encode('utf8')
        os.lseek(fd, 1, os.SEEK_SET)
        os.ftruncate(fd, 1)
        os.write(fd, note)
        yield
    finally:
        if fd is not None:
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            os.close(fd)

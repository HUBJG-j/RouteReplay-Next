"""Local desktop workflow. Credentials and raw UI snapshots are never persisted."""
import base64
from contextlib import contextmanager
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import threading
import tempfile
import time
import urllib.request
from urllib.parse import urlparse
from runtime_context import require_desktop_context
from diagnostics import CommandTracker

FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
SPORTS = 'net.crigh.hzkjsport'
OWN = 'lab.route.replay'
SCHOOL_URL = 'http://petzjk.hust.edu.cn/cgapp-server/uploads/version/%E5%8D%8E%E4%B8%AD%E5%A4%A7%E4%BD%93%E8%82%B264%E4%BD%8D.apk'
SCHOOL_HASH = 'f2a2b88c081bbb71a29e435fcd1f183d407fa64b896308678978aa7acb570590'
INSTALLER_URL = 'https://mumu.nie.netease.com/api/dl/win?channel=gwwin'
ACTIVE = {'starting', 'running'}
_INSTANCE_LOCK = threading.RLock()
_INSTANCE_OWNERS = {}
_CREATE_LOCK = threading.Lock()
_ADB_LOCK = threading.RLock()
_ADB_PROTOCOLS = {}
_ADB_PORT = 5037
_MANAGER_LOCK = threading.Lock()
_MUMU_CLI_LOCK = threading.RLock()
HELPER_ATTEMPTS = 4


def _adb_version():
    """Read the server without letting an adb client kill/restart it."""
    def read_exact(connection, size):
        result = b''
        while len(result) < size:
            block = connection.recv(size-len(result))
            if not block:
                raise RuntimeError('ADB 服务握手中断；未重启现有服务')
            result += block
        return result
    last_error=None
    for attempt in range(3):
        try:
            # Windows may take just over two seconds to report WSAECONNREFUSED.
            connection = socket.create_connection(('127.0.0.1', _ADB_PORT), timeout=4)
        except ConnectionRefusedError:
            return None  # Only a refused connection permits starting a daemon.
        except OSError as error:
            last_error=error
            if attempt<2:
                time.sleep(.25); continue
            raise RuntimeError('无法探测现有 ADB 服务；未启动替代服务：'+str(error)) from error
        try:
            with connection:
                connection.sendall(b'000chost:version')
                if read_exact(connection, 4) != b'OKAY':
                    raise ValueError('not an ADB server')
                size = int(read_exact(connection, 4), 16)
                if size != 4:
                    raise ValueError('invalid ADB version length')
                return int(read_exact(connection, size), 16)
        except (OSError, ValueError, RuntimeError) as error:
            last_error=error
            if attempt<2:
                time.sleep(.25); continue
            raise RuntimeError('ADB 端口被占用或服务尚未就绪；未终止现有服务：'+str(error)) from error


@contextmanager
def _adb_start_lock(timeout=20):
    # Thread lock plus OS file lock: independent panels/processes must also wait.
    with _ADB_LOCK:
        path = Path(tempfile.gettempdir())/('RouteReplay-adb-%s.lock' % _ADB_PORT)
        with path.open('a+b') as handle:
            handle.seek(0, 2)
            if not handle.tell():
                handle.write(b'0'); handle.flush()
            deadline = time.monotonic()+timeout
            while True:
                try:
                    handle.seek(0)
                    if os.name == 'nt':
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError('等待其他配置启动 ADB 超时；未重启现有服务')
                    time.sleep(.05)
            try:
                yield
            finally:
                handle.seek(0)
                if os.name == 'nt':
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_UN)


def ensure_workflow_adb(executable, tracker=None, stage=''):
    """Serialize cold start; refuse incompatible servers rather than replacing."""
    with _adb_start_lock():
        key = str(Path(executable).resolve())
        if key not in _ADB_PROTOCOLS:
            info = _execute([str(executable), 'version'], 5, tracker, stage, label='adb version')
            match = re.search(r'Android Debug Bridge version 1\.0\.(\d+)', info.stdout)
            if info.returncode or not match:
                raise RuntimeError('无法确认 MuMu ADB 客户端版本：'+info.stderr+info.stdout)
            _ADB_PROTOCOLS[key] = int(match.group(1))
        expected = _ADB_PROTOCOLS[key]
        actual = _adb_version()
        if actual is None:
            started = _execute([str(executable), '-P', str(_ADB_PORT), 'start-server'], 15, tracker, stage,
                               label='adb start-server')
            actual = _adb_version()
            if actual is None:
                raise RuntimeError('ADB 启动失败（退出码 %s）：%s' %
                                   (started.returncode, (started.stderr+started.stdout).strip()))
        if actual != expected:
            raise RuntimeError('现有 ADB 服务协议 %s 与 MuMu 客户端 %s 不匹配；为保护其他配置，未终止或替换服务。请先结束其他 ADB 工具的任务并统一版本。' % (actual, expected))

def pace_bounds(seconds):
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 36 <= seconds <= 3600:
        raise ValueError('配速必须在 0:36–60:00 / km 之间')
    mean = 3600/seconds
    # Symmetric pace interval, constrained by the route engine speed limit.
    fraction = min(.05, max(0, 1-mean/100))
    return mean/(1+fraction), min(100, mean/(1-fraction))

SPORT_BUILDS = {
    '1.1.0': {'file':'hust-sports-1.1.0.apk','hash':'6c90c289b056bc92df2099e6416e1b2eea1f513c91f5a783cdf44b8ea2cc8dc9','abi':'armeabi-v7a'},
    '1.2.1': {'file':'hust-sports-1.2.1.apk','hash':SCHOOL_HASH,'abi':'arm64-v8a'},
}


def sports_installation_matches(details, version, exists):
    if exists and version=='1.1.0' and 'versionName=1.1.0' not in details:
        raise RuntimeError('此实例已有其他版本。不会覆盖降级或清除数据；请选择“自动新建干净实例”使用 1.1.0 兼容版。')
    return exists and 'versionName='+version in details and 'primaryCpuAbi='+SPORT_BUILDS[version]['abi'] in details


def console_python():
    executable=Path(sys.executable)
    if executable.name.lower()=='pythonw.exe':
        sibling=executable.with_name('python.exe')
        if sibling.is_file():
            return str(sibling)
    return sys.executable


def command_environment(executable):
    env=os.environ.copy()
    env['ROUTE_PYTHON']=console_python()
    # Pin the same loopback server in PowerShell -> Python -> adb descendants.
    for key in list(env):
        if key.casefold() in {'adb_server_socket', 'android_adb_server_port', 'android_adb_server_address'}:
            env.pop(key)
    # No -H/address: adb treats even 127.0.0.1 as remote and refuses cold start.
    # tcp:PORT uses adb's default loopback listener and permits local startup.
    env['ADB_SERVER_SOCKET']='tcp:'+str(_ADB_PORT)
    env['ANDROID_ADB_SERVER_PORT']=str(_ADB_PORT)

    if Path(str(executable)).stem.lower()=='powershell':
        # Let Windows PowerShell construct its own module search path instead of
        # inheriting a parent PowerShell 7 installation's module directories.
        for key in list(env):
            if key.casefold()=='psmodulepath':
                env.pop(key)
    return env


def _execute(command, timeout, tracker=None, stage='', label=''):
    """Run one console-started subprocess, recording it for diagnostics."""
    args = [str(a) for a in command]
    if tracker is None:
        # No command tracker (tests / low-level callers): keep subprocess.run semantics.
        return subprocess.run(args, capture_output=True, encoding='utf-8', errors='replace',
                              timeout=timeout, creationflags=FLAGS, env=command_environment(args[0]))
    entry = tracker.start(args, kind='command', label=label, stage=stage, timeout=timeout)
    try:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   encoding='utf-8', errors='replace', creationflags=FLAGS,
                                   env=command_environment(args[0]))
    except Exception:
        if tracker and entry:
            tracker.finish(entry, error='无法启动进程')
        raise
    if tracker and entry:
        tracker.attach(entry, process.pid)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        stdout, stderr = process.communicate()
        if tracker and entry:
            tracker.finish(entry, returncode=process.returncode, timed_out=True, stdout=stdout, stderr=stderr,
                           error='command timed out after %s seconds' % timeout)
        raise subprocess.TimeoutExpired(args, timeout, output=stdout, stderr=stderr)
    if tracker and entry:
        tracker.finish(entry, returncode=process.returncode, stdout=stdout, stderr=stderr,
                       error='' if process.returncode == 0 else ((stderr+stdout).strip()[:800] or ('exit code %s' % process.returncode)))
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def run(args, timeout=30, check=True, tracker=None, stage=''):
    command = [str(a) for a in args]
    if Path(command[0]).stem.lower() == 'adb':
        ensure_workflow_adb(command[0], tracker=tracker, stage=stage)
        command = [command[0], '-P', str(_ADB_PORT), *command[1:]]
    result = _execute(command, timeout, tracker, stage)
    if check and result.returncode:
        raise RuntimeError((result.stderr+result.stdout).strip() or '命令执行失败')
    return result


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def validated(data, allow_disabled=False):
    result = dict(data)
    result['low'], result['high'] = pace_bounds(result.get('pace_seconds'))
    for name, low, high in [('km', .001, 500), ('pace_seconds', 36, 3600), ('low', .001, 100),
                            ('high', .001, 100), ('deviation', 0, 1000), ('ramp', 0, 60)]:
        value = result.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError('无效参数：'+name)
    mean = 3600/result['pace_seconds']
    if not result['low'] <= mean <= result['high'] or (result['low'] != result['high'] and not result['low'] < mean < result['high']):
        raise ValueError('目标速度必须位于速度区间内；波动时须严格位于内部')
    for name in ('loop', 'random_start', 'orientation', 'automatic', 'fast'):
        if type(result.get(name)) is not bool:
            raise ValueError('无效开关：'+name)
    if type(result.get('direction')) is not int or result['direction'] not in (0, 1, 2):
        raise ValueError('无效方向')
    points = result.get('points')
    if not isinstance(points, list) or not 2 <= len(points) <= 2000:
        raise ValueError('路线需要 2–2000 个点')
    for point in points:
        if not isinstance(point, list) or len(point) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in point):
            raise ValueError('无效路线点')
        if abs(point[0]) > 85.05112878 or abs(point[1]) > 180:
            raise ValueError('路线点超出地图范围')
    if len({tuple(p) for p in points}) < 2:
        raise ValueError('至少需要两个不同的点')
    result['instance'] = str(result.get('instance', ''))
    result['sports_version'] = result.get('sports_version','1.1.0')
    if not isinstance(result['sports_version'],str) or result['sports_version'] not in SPORT_BUILDS:
        raise ValueError('请选择已列明的体育应用版本')
    if result['instance'] and not re.fullmatch(r'\d+', result['instance']):
        raise ValueError('无效实例编号')
    if len(encoded_config(result)) > 24000:
        raise ValueError('路线参数过大，请减少路线点')
    return result


def encoded_config(config):
    return base64.b64encode(gzip.compress(json.dumps(config, separators=(',', ':'), allow_nan=False).encode('utf-8'))).decode('ascii')


class Cancelled(Exception):
    pass


class Workflow:
    def __init__(self, root, data_dir, state_file='workflow.json', validate_saved=True):
        self.root, self.data_dir = Path(root), Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.busy = False
        self.processes = {}
        self.bridge_entries = {}
        self.profile = self.data_dir.name if self.data_dir.parent.name == 'profiles' else 'default'
        self.tracker = CommandTracker(self.data_dir)
        self.home = ''
        self.serial = ''
        self.control_available = False
        self.index = ''
        self.thread = None
        self.instance_key = None
        self.relay_port = 17331
        self.helper_port = 27052
        self.state = {'job': '', 'phase': 'idle', 'message': '设置参数后点击一键开始', 'steps': {}, 'config': None}
        self.state_file = state_file
        saved = self.data_dir/state_file
        if saved.exists():
            try:
                previous = json.loads(saved.read_text('utf-8'))
                idle_record = (previous.get('job') == '' and previous.get('phase') == 'idle'
                               and previous.get('config') is None)
                if idle_record or re.fullmatch(r'[a-f0-9]{32}', previous.get('job', '')):
                    if validate_saved and previous.get('config'):
                        previous['config']=validated(previous['config'], allow_disabled=True)
                    self.state = previous
                    if previous['phase'] not in ('idle', 'complete', 'cancelled', 'failed'):
                        self.state['phase'] = 'paused'
                        self.state['message'] = '上次流程未结束；点击继续后先检测实际状态，不会盲目重启'
                    self.relay_port=previous.get('relay_port',17331)
                    self.helper_port=previous.get('helper_port',27052)
            except (OSError, ValueError, KeyError):
                self.state['message'] = '上次状态文件无法读取，请检查模拟器现状后新建一次流程'

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps({**self.state, 'busy': self.busy}, ensure_ascii=False))

    def save(self):
        with self.lock:
            atomic_json(self.data_dir/self.state_file, self.state)

    def stage(self):
        return self.state.get('phase', '')

    def step(self, name, status, message):
        with self.lock:
            previous = self.state['steps'].get(name)
            changed = not previous or previous.get('status') != status or previous.get('message') != message
            self.state['steps'][name] = {'status': status, 'message': message}
            self.state['phase'], self.state['message'] = name, message
            self.save()
        if changed:
            self.tracker.event('step', phase=name, status=status, message=str(message)[:600])

    def check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def wait(self, seconds):
        if self.cancel.wait(seconds):
            raise Cancelled()

    def ps(self, action, *args, timeout=300):
        return run(['powershell.exe', '-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                    self.root/'Host-Action.ps1', '-Action', action, *args], timeout,
                   tracker=self.tracker, stage=self.stage()).stdout.strip()

    def discover(self, supplied=''):
        if supplied and Path(supplied, 'nx_main/mumu-cli.exe').is_file() and Path(supplied, 'nx_main/adb.exe').is_file():
            self.home = supplied
        else:
            self.home = json.loads(self.ps('discover', timeout=15))['home']
        return self.home

    def cli(self, *args, timeout=30):
        with _MUMU_CLI_LOCK:
            data = json.loads(run([Path(self.home)/'nx_main/mumu-cli.exe', *args], timeout,
                                  tracker=self.tracker, stage=self.stage()).stdout)
        if isinstance(data, dict):
            for field in ('errcode', 'error_code'):
                if data.get(field, 0) != 0:
                    raise RuntimeError('MuMu：'+str(data))
        return data

    def devices(self):
        if not self.home:
            return []
        data = self.cli('info', '--vmindex', 'all')
        rows = [data] if 'index' in data else list(data.values())
        return [d for d in rows if isinstance(d, dict) and str(d.get('android_version', '')).split('.')[0] == '12']

    def ensure_manager(self):
        # Profiles can start together (batch start). MuMu's CLI can block for its
        # whole timeout when two `main launch` requests overlap, which used to
        # fail one profile before the manager was up. Serialize launch/readiness,
        # and after a launch timeout verify real readiness instead of failing at once.
        with _MANAGER_LOCK:
            self.check()
            try:
                self.cli('main','launch')
            except subprocess.TimeoutExpired:
                pass
            deadline=time.monotonic()+60
            while True:
                self.check()
                try:
                    engines=self.cli('main','engine','state').get('return',{})
                    if isinstance(engines,dict) and '12' in engines:
                        return
                except (RuntimeError,subprocess.SubprocessError,OSError):
                    pass
                if time.monotonic()>=deadline:
                    raise RuntimeError('MuMu 主程序或后台服务未在期限内就绪；未开始桥接或运动。')
                self.step('mumu','running','等待 MuMu 主程序和后台服务就绪…')
                self.wait(.5)

    def adb(self, *args, check=True, timeout=30):
        return run([Path(self.home)/'nx_main/adb.exe', '-s', self.serial, *args], timeout, check,
                   tracker=self.tracker, stage=self.stage())

    def wait_user_unlocked(self, timeout=180, step_name='instance'):
        # After a fresh Android boot or a framework restart from the 1.2.1 startup
        # adapter, package service and ADB can answer while user 0 is still locked
        # and system services are still starting. Starting apps/Frida in that window
        # produced process exits and native crashes (observed 2026-12-15).
        deadline = time.monotonic()+timeout
        while True:
            self.check()
            try:
                result = self.adb('shell', 'dumpsys', 'user', check=False, timeout=10)
                if result.returncode == 0 and re.search(r'State:\s*RUNNING_UNLOCKED\b', result.stdout):
                    return
            except (OSError, subprocess.SubprocessError):
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError('Android 用户未解锁或系统尚未完成启动；未继续安装或启动应用')
            self.step(step_name, 'running', '等待 Android 用户解锁与系统启动完成…')
            self.wait(1)

    def reserve_instance(self):
        index=int(self.index)
        if not 0 <= index <= 10000:
            raise ValueError('实例编号超出支持范围 0–10000')
        self.index=str(index)
        key=(str(Path(self.home).resolve()).casefold(),self.index)
        with _INSTANCE_LOCK:
            if key in _INSTANCE_OWNERS and _INSTANCE_OWNERS[key] is not self:
                raise RuntimeError('该实例正在被另一个配置使用；每个账号请选择独立实例')
            _INSTANCE_OWNERS[key]=self
            self.instance_key=key
        self.relay_port=17331+index
        self.helper_port=40000+index
        self.state.update(relay_port=self.relay_port,helper_port=self.helper_port)
        self.save()

    def release_instance(self):
        with _INSTANCE_LOCK:
            if self.instance_key and _INSTANCE_OWNERS.get(self.instance_key) is self:
                del _INSTANCE_OWNERS[self.instance_key]
            self.instance_key=None

    def package(self, name):
        response = self.adb('shell', 'pm', 'path', name, check=False)
        if response.returncode == 0 and re.search(r'^package:', response.stdout, re.M):
            return True
        if response.returncode in (0, 1) and not (response.stdout.strip() or response.stderr.strip()):
            return False
        raise RuntimeError('无法查询应用安装状态：'+response.stdout+response.stderr)

    def download_installer(self):
        self.step('mumu', 'running', '正在从网易官方地址拉取最新引导安装器…')
        destination = self.data_dir/'MuMu-Official-Latest.exe'
        class Redirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                host = (urlparse(newurl).hostname or '').lower()
                if urlparse(newurl).scheme != 'https' or not (host.endswith('.netease.com') or host == 'mumu.163.com'):
                    raise ValueError('官方安装器跳转到未知来源，已停止')
                return super().redirect_request(req, fp, code, msg, headers, newurl)
        temporary = destination.with_suffix('.download')
        with urllib.request.build_opener(Redirect()).open(INSTALLER_URL, timeout=30) as response, temporary.open('wb') as out:
            total = 0
            while block := response.read(1024*256):
                self.check(); total += len(block)
                if total > 30*1024*1024:
                    raise ValueError('引导安装器大小异常')
                out.write(block)
        temporary.replace(destination)
        literal = str(destination).replace("'", "''")
        command = "$s=Get-AuthenticodeSignature -LiteralPath '"+literal+"'; if($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'NetEase'){exit 7}"
        run(['powershell.exe', '-NoProfile', '-Command', command], tracker=self.tracker, stage=self.stage())
        subprocess.Popen([str(destination)], creationflags=FLAGS)
        self.step('mumu', 'waiting', '已打开网易官方安装器。请完成安装、许可及虚拟化提示；本流程会自动检测安装完成。')

    def start(self, config, new=False):
        config = validated(config)
        with self.lock:
            if self.busy:
                return
            if self.state['phase'] == 'complete' and not new:
                return
            if new:
                if self.processes or self.state.get('bridges_started'):
                    raise ValueError('上次桥接尚未清理完成；请先点击停止流程，确认清理完成后再开始新一次')
                if self.state['phase'] not in ('complete', 'failed', 'cancelled', 'idle'):
                    raise ValueError('上次流程尚未结束，请先停止并核对运动状态')
                binding = {key: self.state[key] for key in
                           ('resolved_instance', 'resolved_home', 'resolved_created') if key in self.state}
                self.state = {'job': '', 'phase': 'idle', 'message': '', 'steps': {}, 'config': None, **binding}
            if self.state['job'] and self.state['config'] != config:
                raise ValueError('继续流程使用原参数；请恢复原参数，或停止后选择“开始新一次”')
            if not self.state['job']:
                self.state.update(job=secrets.token_hex(16), config=config)
            self.state.pop('error', None)
            self.state.update(phase='checking',message='正在检测当前环境与已完成步骤…')
            self.cancel.clear(); self.busy = True; self.save()
            self.thread = threading.Thread(target=self.execute, daemon=True)
            self.thread.start()

    def resume(self):
        with self.lock:
            if not self.state.get('job') or not self.state.get('config'):
                raise ValueError('没有可继续的任务')
            if self.state['phase'] in ('complete', 'cancelled', 'failed'):
                raise ValueError('上次任务已结束；请核对状态后选择“开始新一次”')
            self.start(self.state['config'])

    def create_instance(self):
        before = {str(d['index']) for d in self.devices()}
        self.step('instance', 'running', '正在创建全新 Android实例…')
        self.cli('create', '--number', '1', '--version', '12', '--mini', timeout=240)
        created = [d for d in self.devices() if str(d['index']) not in before]
        if len(created) != 1:
            raise RuntimeError('未能确认新实例编号，请在参数面板明确选择实例')
        self.index = str(created[0]['index'])
        # 新实例默认以当前 RouteReplay 配置名命名，便于在 MuMu 管理器中辨认。
        self.cli('rename', '--vmindex', self.index, '--name', self.profile, timeout=30)

    def remembered_instance(self, devices):
        remembered = self.state.get('resolved_instance', '')
        if not remembered:
            return ''
        home = self.state.get('resolved_home')
        if home and Path(home).resolve() != Path(self.home).resolve():
            raise RuntimeError('MuMu 安装目录已变化；请明确选择此配置使用的实例，再开始新一次')
        device = next((d for d in devices if str(d.get('index')) == remembered), None)
        if device is None:
            raise RuntimeError('此配置绑定的实例 '+remembered+' 不存在；请选择实例后开始新一次，不会自动创建空白账号实例')
        created = self.state.get('resolved_created')
        if created is not None and device.get('created_timestamp') != created:
            raise RuntimeError('绑定实例的创建标识已变化；请确认账号所在实例，再明确选择并开始新一次')
        return remembered

    def remote(self):
        last_error=None
        for attempt in range(3):
            try:
                try:
                    # FLAG_RECEIVER_FOREGROUND (0x10000000) routes the status query
                    # around a stalled background broadcast queue (observed on MuMu
                    # 6.8.21/6.8.23/6.8.25 right after user unlock).
                    text = self.adb('shell', 'am', 'broadcast', '-f', '0x10000020', '-n', OWN+'/.DesktopStatusReceiver', timeout=10).stdout
                except subprocess.TimeoutExpired:
                    # Retry only this read, and only if the guest shell still responds.
                    # An adb transport marked "device" does not prove shell readiness.
                    probe = self.adb('shell', 'echo', 'ROUTE_STATUS_LINK_OK', timeout=3).stdout
                    if probe.strip() != 'ROUTE_STATUS_LINK_OK':
                        raise RuntimeError('ADB shell 未返回就绪标记')
                    self.check()
                    text = self.adb('shell', 'am', 'broadcast', '-f', '0x10000020', '-n', OWN+'/.DesktopStatusReceiver', timeout=15).stdout
                match = re.search(r'data="([A-Za-z0-9+/=]+)"', text)
                if not match:
                    raise ValueError('状态接口未返回有效数据')
                result=json.loads(base64.b64decode(match[1]).decode('utf-8'))
                if not isinstance(result,dict) or result.get('state') not in {'idle','starting','running','complete','failed','cancelled','interrupted'}:
                    raise ValueError('状态接口返回未知任务状态')
                self.control_available=True
                self.state.pop('remote_status_unknown',None)
                return result
            except (subprocess.SubprocessError, OSError, RuntimeError, ValueError) as exc:
                last_error=exc
                try:
                    self.tracker.event('status_query_error', attempt=attempt+1, error=repr(exc)[:400])
                except Exception:
                    pass
                if attempt<2:
                    self.check()
                    time.sleep(1.0)
                    continue
        self.control_available=False
        self.state['preserve_instance']=True
        self.state['remote_status_unknown']=True
        self.save()
        raise RuntimeError('所选实例 '+str(self.index)+' 的 ADB 或任务状态接口无响应，无法确认是否已有运动。已保留实例，不会重发起跑命令或自动关闭。请检查实例；确认没有进行中的运动后，仅重启该实例再试。') from last_error

    def ensure_location_ready(self):
        permissions=('ACCESS_COARSE_LOCATION','ACCESS_FINE_LOCATION')
        def granted(text,name):
            return bool(re.search(r'android\.permission\.'+name+r':\s*granted=true\b',text))
        self.adb('shell','cmd','location','set-location-enabled','true')
        for package in (OWN,SPORTS):
            details=self.adb('shell','dumpsys','package',package).stdout
            for permission in permissions:
                if not granted(details,permission):
                    self.adb('shell','pm','grant',package,'android.permission.'+permission)
            # pm grant normally restores foreground app-ops too. Repair an explicit
            # denial only for the two location apps, if it remains after the requested grant.
            operations=self.adb('shell','cmd','appops','get',package).stdout
            for operation in ('COARSE_LOCATION','FINE_LOCATION'):
                if re.search(r'\b'+operation+r':\s*(?:ignore|deny|errored)\b',operations):
                    self.adb('shell','cmd','appops','set','--uid',package,operation,'foreground')
            details=self.adb('shell','dumpsys','package',package).stdout
            operations=self.adb('shell','cmd','appops','get',package).stdout
            enabled=self.adb('shell','cmd','location','is-location-enabled').stdout.strip()
            if (not all(granted(details,p) for p in permissions) or enabled!='true' or
                    re.search(r'\b(?:COARSE_LOCATION|FINE_LOCATION):\s*(?:ignore|deny|errored)\b',operations)):
                raise RuntimeError('回放或体育应用的精确定位授权或系统定位未生效；自动设置后核验失败，尚未发送起跑命令。请检查所选实例的权限设置。')
        return {'coarse':True,'fine':True,'sports_fine':True,'system_location':True,'mode':'MuMu GNSS'}

    def stop_remote(self):
        if not self.serial or not self.state['job'] or not self.control_available:
            return
        remote = self.remote()
        if remote.get('job') == self.state['job'] and remote.get('state') in ACTIVE | {'interrupted'}:
            self.adb('shell', 'am', 'start', '-n', OWN+'/.DesktopActivity', '--es', 'job', self.state['job'], '--es', 'command', 'STOP')

    def start_bridge(self, name, script):
        folder = self.data_dir/'jobs'/self.state['job']
        folder.mkdir(parents=True, exist_ok=True)
        ready = folder/'compat.ready'
        stop = folder/(name+'.stop')
        stop.unlink(missing_ok=True)
        stdout, stderr = folder/(name+'.log'), folder/(name+'.err')
        arguments = ['powershell.exe', '-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', self.root/script,
                     '-MuMuHome', self.home, '-Instance', self.index, '-StopFile', stop,
                     '-RelayPort', self.relay_port,
                     *(['-HostPort', self.helper_port] if name == 'helper' else []),
                     '-CompatReadyFile' if name == 'relay' else '-ReadyFile', ready]
        ensure_workflow_adb(Path(self.home)/'nx_main/adb.exe', tracker=self.tracker, stage=self.stage())
        entry = self.tracker.start(arguments, kind='bridge', label=name, stage=self.stage())
        try:
            with stdout.open('wb') as out, stderr.open('wb') as err:
                process = subprocess.Popen([str(a) for a in arguments], stdout=out, stderr=err, creationflags=FLAGS, env=command_environment(arguments[0]))
        except Exception:
            self.tracker.finish(entry, error='无法启动桥接进程')
            raise
        self.tracker.attach(entry, process.pid)
        self.bridge_entries[name] = entry
        self.processes[name] = (process, stop, stdout, stderr)
        self.state.setdefault('bridges_started', []).append(name)
        self.save()
        deadline = time.monotonic()+75
        while time.monotonic() < deadline:
            self.check()
            text = stdout.read_text('utf-8', errors='replace')
            if process.poll() is not None:
                # This child has exited. Keep the job's stop files and resource checks,
                # but report its startup exit status only here.
                del self.processes[name]
                err_text = stderr.read_text('utf-8', errors='replace')
                self.tracker.finish(entry, returncode=process.returncode, stdout=text, stderr=err_text,
                                    error=err_text[-800:] or text[-800:] or ('exit code %s' % process.returncode))
                self.bridge_entries.pop(name, None)
                raise RuntimeError(name+' 启动失败：'+err_text[-1800:]+text[-800:])
            if re.search(r'^Ready:', text, re.M):
                if name == 'helper' and (not ready.exists() or time.time()-ready.stat().st_mtime > 5):
                    self.wait(.3); continue
                return
            self.wait(.3)
        raise RuntimeError(name+' 未在期限内 Ready')

    def cleanup(self):
        errors = []
        for name in ('helper', 'relay'):
            if name not in self.processes:
                continue
            process, stop, out, err = self.processes[name]
            stop.write_text('stop', encoding='ascii')
            try:
                code = process.wait(timeout=35)
                del self.processes[name]
                err_text = err.read_text('utf-8', errors='replace')
                out_text = out.read_text('utf-8', errors='replace')
                self.finish_bridge(name, code, out_text, err_text)
                if code:
                    errors.append(name+' 清理退出码 '+str(code)+': '+err_text[-1000:])
            except subprocess.TimeoutExpired:
                errors.append(name+' 清理超时；请重启所选实例后再使用')
        # After a desktop restart, request cleanup only through this job's own stop files.
        # Verify both public relay and helper heartbeat disappear; do not kill an unknown process.
        folder = self.data_dir/'jobs'/self.state['job']
        if self.state.get('bridges_started'):
            for name in self.state['bridges_started']:
                (folder/(name+'.stop')).write_text('stop', encoding='ascii')
            deadline = time.monotonic()+40
            while True:
                with socket.socket() as probe:
                    probe.settimeout(.5)
                    listening = probe.connect_ex(('127.0.0.1', self.relay_port)) == 0
                helper_active = (folder/'compat.ready').exists()
                if not listening and not helper_active:
                    self.state['bridges_started'] = []; self.save(); break
                if time.monotonic() > deadline:
                    errors.append('旧桥接退出未能确认，请重启所选实例后再使用'); break
                time.sleep(.5)
        if errors:
            raise RuntimeError('\n'.join(errors))

    def finish_bridge(self, name, code, out='', err=''):
        entry = self.bridge_entries.pop(name, None)
        if entry is not None:
            self.tracker.finish(entry, returncode=code, stdout=out, stderr=err,
                                error='' if code == 0 else ((err.strip() or out.strip() or ('exit code %s' % code))[:800]))

    def diagnostics_snapshot(self):
        state = self.snapshot()
        logs = {}
        job = state.get('job', '')
        if re.fullmatch(r'[a-f0-9]{32}', job):
            folder = self.data_dir/'jobs'/job
            for name in ('relay.log', 'relay.err', 'helper.log', 'helper.err', 'compat.ready'):
                path = folder/name
                try:
                    if path.is_file():
                        info = path.stat()
                        text = path.read_text('utf-8', errors='replace')
                        logs[name] = {'size': info.st_size, 'mtime': info.st_mtime, 'tail': text[-8000:]}
                except OSError:
                    pass
        return {'profile': self.profile, 'phase': state.get('phase'), 'busy': bool(state.get('busy')),
                'message': state.get('message', ''), 'error': state.get('error', ''), 'job': job,
                'steps': state.get('steps', {}),
                'config_instance': (state.get('config') or {}).get('instance') or state.get('resolved_instance') or '',
                'running': self.tracker.running(), 'recent': self.tracker.history(80), 'logs': logs}

    def exit_mumu(self):
        if not self.home or not self.index:
            return
        if self.state.get('remote_status_unknown'):
            raise RuntimeError('任务状态无法确认，已保留所选实例；请先确认是否有进行中的运动。')
        if self.state.get('preserve_instance') or (self.state.get('start_command_sent') and self.state.get('phase')!='complete'):
            raise RuntimeError('运动启动命令可能已发送，未自动关闭实例；请先在原应用确认运动结束。')
        self.cli('control', '--vmindex', self.index, 'shutdown')
        deadline=time.monotonic()+60
        while self.cli('info', '--vmindex', self.index).get('is_process_started'):
            if time.monotonic()>deadline:
                raise RuntimeError('所选实例未能在期限内退出')
            time.sleep(.5)
        receipt={'complete':True,'instance':self.index,'scope':'selected instance only'}
        self.state['mumu_exit']=receipt
        self.serial=''
        self.save()

    def monitor(self):
        self.step('simulation', 'running', '正在等待路线 APK 确认启动…')
        deadline = time.monotonic()+30
        while True:
            self.check()
            remote = self.remote()
            if remote.get('job') != self.state['job']:
                if time.monotonic() > deadline:
                    raise RuntimeError('APK 没有确认本次任务编号，不会重发起跑命令')
                self.wait(1); continue
            state = remote['state']
            if state == 'complete':
                self.step('simulation', 'done', '路线 APK 已确认本次回放结束')
                self.step('end', 'done', remote['message'])
                self.cleanup()
                self.state.update(phase='complete', message=remote['message']+'；桥接已停止。服务端计入结果请在原应用查看。')
                self.save(); return
            if state in ('failed', 'cancelled', 'interrupted'):
                raise RuntimeError(remote['message']+'；请核对原应用运动状态，程序不会自动重跑')
            if time.time()*1000-remote.get('updated', 0) > 20000:
                raise RuntimeError('APK 状态心跳中断；不会重复起跑，请检查模拟器和原应用')
            self.step('simulation', 'running', remote['message'])
            for name, (process, _stop, out, err) in self.processes.items():
                if process.poll() is not None:
                    err_text = err.read_text('utf-8', errors='replace')
                    self.finish_bridge(name, process.returncode, out.read_text('utf-8', errors='replace'), err_text)
                    raise RuntimeError(name+' 意外退出：'+err_text[-1000:])
            self.wait(2)

    def guest_boot_id(self):
        try:
            result=self.adb('shell','cat','/proc/sys/kernel/random/boot_id',check=False,timeout=8)
            return result.stdout.strip() if result.returncode==0 else ''
        except (OSError,subprocess.SubprocessError):
            return ''

    @staticmethod
    def helper_failure_retryable(error):
        text=str(error)
        if any(token in text for token in ('COMPAT_TARGET_TERMINATED','COMPAT_ATTACH_FAILED','COMPAT_ALREADY_ATTEMPTED','COMPAT_TARGET_CHANGED')):
            return True
        return 'COMPAT_HELPER_FAILED' in text and ('No such process' in text or 'signal 9' in text or 'target process' in text)

    def wait_for_sports_home(self, ui, first_snapshot=None, step_name='login',
                             waiting_message='请在模拟器中完成登录/权限提示并回到“开始锻炼”首页；检测成功后自动继续。不读取或保存密码。',
                             timeout=1800):
        from automation import find_control, nodes
        from startup import StartupError
        deadline = time.monotonic()+timeout
        retry_clicks = 0
        read_failures = 0
        while True:
            self.check()
            self.step(step_name, 'waiting', waiting_message)
            try:
                xml = first_snapshot if first_snapshot is not None else ui.snapshot()
                first_snapshot = None
                # Validate before treating the dump as an application state.
                nodes(xml)
                read_failures = 0
            except (OSError,subprocess.SubprocessError,RuntimeError):
                read_failures += 1
                if read_failures >= 3:
                    raise StartupError('体育应用页面连续不可读取；请检查应用是否退出或崩溃，未开始桥接或模拟。')
                self.wait(1); continue
            if find_control(xml, ids=(SPORTS+':id/btn_finish',)):
                self.state['preserve_instance']=True; self.save()
                raise RuntimeError('原应用已有运动未处理，不会重复起跑')
            if find_control(xml, texts=('开始锻炼',)):
                return
            retry_button = find_control(xml, ids=(SPORTS+':id/error_retry_view',))
            if retry_button is not None:
                if retry_clicks >= 3:
                    raise RuntimeError('体育应用停留在“数据获取失败”页面，无法进入“开始锻炼”首页；未发送起跑命令。请检查网络/账号后点击“开始新一次”。')
                retry_clicks += 1
                self.step(step_name, 'waiting', f'体育应用数据获取失败，正在自动点击重试（{retry_clicks}/3）…')
                try:
                    ui.tap(retry_button)
                except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
                    raise RuntimeError('体育应用数据获取失败，重试按钮点击失败：'+str(exc)) from exc
                self.wait(3)
                continue
            if time.monotonic() > deadline:
                if step_name == 'login':
                    raise RuntimeError('等待登录超时。完成登录后点击继续')
                raise RuntimeError('等待体育应用“开始锻炼”首页超时；未发送起跑命令。请检查应用后重试。')
            self.wait(2)

    def reopen_sports_home(self):
        sys.path.insert(0, str(self.root/'mumu'))
        from automation import AdbUI
        from startup import wait_readable_startup
        def invoke(*args, timeout=10):
            result=run(args, timeout, check=False, tracker=self.tracker, stage=self.stage())
            if result.returncode:
                raise subprocess.CalledProcessError(result.returncode,args,output=result.stdout,stderr=result.stderr)
            return result.stdout.strip()
        # Attempt markers are bound to a PID. Close the old process so the retry
        # always injects a fresh sports-app process instead of reusing it.
        self.adb('shell','am','force-stop',SPORTS,check=False,timeout=10)
        self.wait(1)
        ui=AdbUI(Path(self.home)/'nx_main/adb.exe', self.serial, invoke)
        try:
            ui.launch()
            first_snapshot=wait_readable_startup(ui,self.check,lambda text:self.step('bridges','running',text),sleep=self.wait)
            self.wait_for_sports_home(ui, first_snapshot, step_name='bridges',
                waiting_message='兼容辅助注入失败；正在重新打开体育应用并等待“开始锻炼”首页。如出现登录页请手动登录。',
                timeout=300)
        finally:
            ui.close()

    @staticmethod
    def helper_failure_killed_target(error):
        text=str(error)
        if 'COMPAT_TARGET_TERMINATED' in text or 'COMPAT_ATTACH_FAILED' in text:
            return True
        return 'COMPAT_HELPER_FAILED' in text and ('No such process' in text or 'signal 9' in text or 'target process' in text)

    def cold_restart_instance(self, config):
        if self.state.get('start_command_sent'):
            raise RuntimeError('起跑命令已发送；不会冷重启实例')
        if not self.manage_exit:
            raise RuntimeError('所选实例不是本流程启动的；不会自动冷重启，请手动重启实例后再试')
        self.cleanup()
        self.step('bridges','running','兼容辅助连续注入失败，正在冷重启所选 Android实例并重新准备…')
        self.exit_mumu()
        self.cli('control','--vmindex',self.index,'launch')
        deadline=time.monotonic()+240
        while True:
            self.check(); device=self.cli('info','--vmindex',self.index)
            if device.get('is_android_started') and device.get('adb_host_ip')=='127.0.0.1':
                break
            if time.monotonic()>deadline:
                raise RuntimeError('冷重启后的 Android实例 未在期限内启动')
            self.wait(1)
        self.serial='127.0.0.1:'+str(device['adb_port'])
        run([Path(self.home)/'nx_main/adb.exe','connect',self.serial], tracker=self.tracker, stage=self.stage())
        self.adb('wait-for-device', timeout=120)
        self.wait_user_unlocked(step_name='bridges')
        if config['sports_version']=='1.2.1':
            from startup_compat12 import prepare_startup
            prepare_startup(self.index,self.state['resolved_created'],
                lambda:self.cli('info','--vmindex',self.index),self.adb,self.check,
                lambda text:self.step('bridges','running',text))
            self.wait_user_unlocked(step_name='bridges')
        self.state['location_access']=self.ensure_location_ready()
        self.reopen_sports_home()

    def start_automatic_bridges(self, config, attempts=HELPER_ATTEMPTS):
        if self.state.get('start_command_sent'):
            raise RuntimeError('起跑命令已发送；不会重新打开应用或重试辅助注入')
        self.step('bridges','running','正在启动定位中继与兼容辅助…')
        self.manage_exit=True
        self.start_bridge('relay','Start-MuMuReplay.ps1')
        if config['sports_version']=='1.2.1' and not config['automatic']:
            self.step('bridges','done','定位中继已就绪；请自行在体育应用内开始和结束运动')
            return
        boot_before=self.guest_boot_id()
        target_kills=0; cold_restarted=False; attempt=1
        while attempt<=attempts:
            try:
                self.start_bridge('helper','Start-HustGpsTest.ps1')
                self.step('bridges','done','两项桥接已达到 Ready')
                return
            except Exception as error:
                if self.state.get('start_command_sent') or not self.helper_failure_retryable(error):
                    raise
                boot_after=self.guest_boot_id()
                if not boot_before or boot_after!=boot_before:
                    raise RuntimeError('Android实例在辅助注入期间重启或 ADB 中断，未发送起跑命令；请等待实例稳定后点击“开始新一次”。') from error
                if attempt>=attempts:
                    raise
                if self.helper_failure_killed_target(error):
                    target_kills+=1
                self.state['bridges_started']=[name for name in self.state.get('bridges_started',[]) if name!='helper']
                self.save()
                self.tracker.event('helper_retry',attempt=attempt+1,reason=str(error)[:300],target_kills=target_kills)
                if target_kills>=2 and not cold_restarted and self.manage_exit:
                    cold_restarted=True; target_kills=0; attempt+=1
                    self.step('bridges','running','兼容辅助连续两次注入失败，正在冷重启所选 Android实例并重新准备（未发送起跑命令）…')
                    self.wait(1)
                    self.cold_restart_instance(config)
                    boot_before=self.guest_boot_id()
                    self.start_bridge('relay','Start-MuMuReplay.ps1')
                    continue
                self.step('bridges','running',f'辅助注入失败，体育应用进程被系统终止；正在重新打开体育应用并重试（{attempt+1}/{attempts}）…')
                self.wait(1)
                self.reopen_sports_home()
                attempt+=1

    def execute(self):
        self.manage_exit=False
        try:
            require_desktop_context()
            config = self.state['config']; self.check()
            supplied = config.get('mumu_home', '')
            if not self.discover(supplied):
                self.download_installer()
                deadline = time.monotonic()+1800
                while not self.discover(supplied):
                    self.check()
                    if time.monotonic() > deadline:
                        raise RuntimeError('等待 MuMu 安装超时。安装完成后可点击继续')
                    self.wait(3)
            self.ensure_manager()
            version = self.cli('version')['version']
            self.step('mumu', 'skipped', '已检测到 MuMu '+version+'，跳过安装；更新由官方更新器处理')
            engines = self.cli('main', 'engine', 'state').get('return', {})
            engine12 = engines.get('12', {})
            if not engine12.get('installed'):
                self.step('instance', 'running', '正在通过 MuMu 官方命令下载和安装 Android 12 引擎；请处理官方安装提示…')
                if not engine12.get('installing'):
                    self.cli('main', 'engine', 'install', '--version', '12', timeout=60)
                deadline = time.monotonic()+1800
                while not self.cli('main', 'engine', 'state').get('return', {}).get('12', {}).get('installed'):
                    self.check()
                    if time.monotonic() > deadline:
                        raise RuntimeError('等待 Android 12 引擎安装超时，请在 MuMu 管理器中完成后继续')
                    self.wait(3)
            with _CREATE_LOCK:
                devices = self.devices()
                self.index = config['instance']
                if not self.index:
                    remembered = self.remembered_instance(devices)
                    if remembered:
                        self.index = remembered
                    else:
                        self.create_instance()
                        self.state['resolved_instance'] = self.index; self.save()
                self.reserve_instance()
            device = self.cli('info', '--vmindex', self.index)
            if str(device.get('android_version', '')).split('.')[0] != '12':
                raise RuntimeError('当前桥接需要兼容的 Android实例')
            self.state.update(resolved_instance=self.index, resolved_home=self.home,
                              resolved_created=device.get('created_timestamp'))
            self.save()
            # Preserve a VM the user already had open if preflight fails.
            self.manage_exit=not device.get('is_process_started',False)
            if not device.get('is_android_started'):
                self.cli('control', '--vmindex', self.index, 'launch')
            deadline = time.monotonic()+240
            while True:
                self.check(); device = self.cli('info', '--vmindex', self.index)
                if device.get('is_android_started') and device.get('adb_host_ip') == '127.0.0.1':
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError('Android 12 启动超时')
                self.step('instance', 'running', '等待 Android 12 启动…'); self.wait(1)
            self.serial = '127.0.0.1:'+str(device['adb_port'])
            run([Path(self.home)/'nx_main/adb.exe', 'connect', self.serial], tracker=self.tracker, stage=self.stage())
            self.adb('wait-for-device', timeout=120)
            self.wait_user_unlocked()
            self.step('instance', 'done', 'Android实例 '+self.index+' 已就绪')
            build=SPORT_BUILDS[config['sports_version']]
            for package, apk, expected in [(OWN, self.root/'route-replay-lab.apk', ''),
                                         (SPORTS, self.root/'apps'/build['file'], build['hash'])]:
                exists = self.package(package)
                details = self.adb('shell', 'dumpsys', 'package', package).stdout if exists else ''
                current = (bool(re.search(r'versionCode=11\b', details)) if package == OWN else sports_installation_matches(details,config['sports_version'],exists))
                if exists and current:
                    self.step('apk', 'skipped', package+' 已安装匹配版本，跳过'); continue
                self.step('apk', 'running', '正在安装/覆盖更新 '+package+'，保留数据…')
                if not apk.exists():
                    raise RuntimeError('安装包缺失，请完整解压 ZIP：'+apk.name)
                abi_args = ['-Abi', build['abi']] if package == SPORTS else []
                self.ps('install', '-MuMuHome', self.home, '-Serial', self.serial, '-Instance', self.index,
                        '-Apk', str(apk), '-Package', package, '-Hash', expected, *abi_args, timeout=600)
            self.step('apk', 'done', '两款 APK 均已确认安装')
            self.ps('engine', '-MuMuHome', self.home, timeout=15)
            remote = self.remote()
            if remote.get('job') == self.state['job'] and remote['state'] in ACTIVE | {'complete'}:
                self.step('login', 'skipped', '检测到本次任务已启动或完成，不再登录、起跑或重复提交')
                self.step('bridges', 'skipped', '保持原任务桥接，开始读取现有任务状态')
                self.manage_exit=True
                self.monitor(); return
            if remote.get('state') in ACTIVE | {'interrupted'}:
                self.state['preserve_instance']=True; self.save()
                raise RuntimeError('APK 中有未处理任务，先在模拟器或停止按钮处理；不会接管或重复起跑')
            if remote.get('job') == self.state['job'] and remote.get('state') in ('failed', 'cancelled', 'interrupted'):
                raise RuntimeError('本次任务已停止；请核对运动状态后选择“开始新一次”')
            sys.path.insert(0, str(self.root/'mumu'))
            if config['sports_version']=='1.2.1':
                from startup_compat12 import prepare_startup
                prepare_startup(self.index,self.state['resolved_created'],
                    lambda:self.cli('info','--vmindex',self.index),self.adb,self.check,
                    lambda text:self.step('login','running',text))
                # The adapter restarts the framework; wait for user unlock/boot
                # completion again before automated app/Frida interaction.
                # Use the login step here so the already-done instance step stays done.
                self.wait_user_unlocked(step_name='login')
            self.step('location','running','正在自动设置并核验两款应用的精确定位权限…')
            self.state['location_access']=self.ensure_location_ready()
            self.step('location','done','精确定位和系统定位已确认，无需手动选择模拟位置应用')
            from automation import AdbUI, find_control, FlowError
            from startup import wait_readable_startup, StartupError
            def invoke(*args, timeout=10):
                result=run(args, timeout, check=False, tracker=self.tracker, stage=self.stage())
                if result.returncode:
                    raise subprocess.CalledProcessError(result.returncode,args,output=result.stdout,stderr=result.stderr)
                return result.stdout.strip()
            ui = AdbUI(Path(self.home)/'nx_main/adb.exe', self.serial, invoke)
            try:
                ui.launch()
                first_snapshot=wait_readable_startup(ui,self.check,lambda text:self.step('login','running',text),sleep=self.wait)
                self.wait_for_sports_home(ui, first_snapshot, step_name='login')
            finally:
                ui.close()
            self.step('login', 'done', '已识别登录后的首页，跳过输入账号密码')
            self.start_automatic_bridges(config)
            self.check()
            self.state['location_access']=self.ensure_location_ready()
            # Query immediately before sending the start once. Never retry an ambiguous start.
            remote = self.remote()
            if remote.get('job') == self.state['job'] or remote.get('state') in ACTIVE | {'interrupted'}:
                raise RuntimeError('启动前状态已变化，不重发开始命令，请检查模拟器')
            self.state['start_command_sent']=True; self.save()
            self.adb('shell', 'am', 'start', '-n', OWN+'/.DesktopActivity', '--es', 'job', self.state['job'],
                     '--es', 'config', encoded_config(config), timeout=20)
            self.monitor()
        except Cancelled:
            try:
                try:
                    self.stop_remote()
                finally:
                    self.cleanup()
                self.state.update(phase='cancelled', message='流程已停止。若原应用已起跑，请手动确认结束；不会补做提交。')
            except Exception as exc:
                self.state.update(phase='failed', message='停止未能完全确认：'+str(exc), error='停止未能完全确认：'+str(exc))
            self.save()
        except Exception as exc:
            errors = str(exc)
            if self.state.get('phase')=='bridges' and not self.state.get('start_command_sent'):
                self.manage_exit=False
                errors+='\n桥接在起跑前失败，已保留所选实例供检查；不会自动重新连接或起跑。'
            try:
                try:
                    self.stop_remote()
                finally:
                    self.cleanup()
            except Exception as cleanup:
                errors += '\n清理：'+str(cleanup)
            self.state.update(phase='failed', message=errors, error=errors)
            self.tracker.event('error', message=errors[:1000])
            self.save()
        finally:
            if self.index and self.home and self.manage_exit:
                self.state.setdefault('steps',{})['shutdown']={'status':'running','message':'正在关闭实例并核对 MuMu 后台进程…'}
                self.save()
                try:
                    self.exit_mumu()
                    self.state['steps']['shutdown']={'status':'done','message':'所选实例已确认退出；其他实例及 MuMu 主程序保留'}
                    self.save()
                except Exception as exc:
                    self.state['steps']['shutdown']={'status':'failed','message':str(exc)}
                    self.state['message']+='\n完整退出：'+str(exc)
                    self.save()
            if not self.processes and not self.state.get('bridges_started'):
                self.release_instance()
            with self.lock:
                self.busy = False

    def stop(self):
        self.cancel.set()
        if not self.busy:
            try:
                try:
                    self.stop_remote()
                finally:
                    self.cleanup()
                self.state.update(phase='cancelled', message='已停止；请核对原应用运动状态')
                self.release_instance()
            except Exception as exc:
                self.state.update(phase='failed', message=str(exc), error=str(exc))
            self.save()


class ScoresWorkflow(Workflow):
    """Open the sports app's exercise-record page without starting a workout."""

    STEPS = ('view_instance', 'view_compat', 'view_app', 'view_records')

    def __init__(self, root, data_dir):
        super().__init__(root, data_dir, state_file='scores.json', validate_saved=False)
        if self.state.get('phase') == 'idle':
            self.state['message'] = '选择实例后打开体育应用“锻炼记录”；不会开始运动'

    @staticmethod
    def _visible(xml):
        mumu = str(Path(__file__).resolve().parents[1] / 'mumu')
        if mumu not in sys.path:
            sys.path.insert(0, mumu)
        from automation import nodes
        root, _parents = nodes(xml)
        ids, texts = set(), set()
        for node in root.iter('node'):
            if node.get('package') != SPORTS or node.get('visible-to-user') == 'false':
                continue
            resource = node.get('resource-id') or ''
            if resource.startswith(SPORTS + ':id/'):
                ids.add(resource.split('/', 1)[1])
            value = (node.get('text') or '').strip()
            if value:
                texts.add(value)
        return ids, texts

    @staticmethod
    def page_kind(xml):
        ids, texts = ScoresWorkflow._visible(xml)
        if ids & {'tv_term', 'tv_adjudge_status', 'tv_alarm'}:
            return 'records'
        if ids & {'btn_start', 'tv_sport_total_tips'}:
            return 'exercise'
        if 'tv_home_model_title' in ids and '开始锻炼' in texts:
            return 'home'
        if ids & {'btn_finish', 'count_down_layout', 'tv_count_down'}:
            return 'workout'
        if any('登录' in text or '统一身份认证' in text for text in texts):
            return 'login'
        if '主页' in texts:
            return 'tab'
        return 'unknown'

    def start_view(self, instance, sports_version, mumu_home=''):
        index = str(instance).strip()
        if not re.fullmatch(r'\d+', index) or not 0 <= int(index) <= 10000:
            raise ValueError('请选择有效的 MuMu 实例')
        if sports_version not in SPORT_BUILDS:
            raise ValueError('不支持的体育应用版本')
        with self.lock:
            if self.busy:
                raise ValueError('看成绩流程正在运行')
            self.cancel.clear()
            self.busy = True
            self.state = {'job': secrets.token_hex(16), 'phase': 'view_pending',
                          'message': '正在准备看成绩流程…', 'steps': {},
                          'config': {'instance': index, 'sports_version': sports_version,
                                     'mumu_home': str(mumu_home or '')}}
            self.save()
            self.thread = threading.Thread(target=self.execute_view,
                                           name='route-scores-' + self.profile, daemon=True)
            self.thread.start()
        return self.snapshot()

    @staticmethod
    def _clickable(xml, texts=(), ids=()):
        mumu = str(Path(__file__).resolve().parents[1] / 'mumu')
        if mumu not in sys.path:
            sys.path.insert(0, mumu)
        from automation import find_control, FlowError
        try:
            return find_control(xml, texts=texts, ids=ids)
        except FlowError:
            # Prefer the first matching visible control instead of leaving the
            # otherwise-safe records navigation stuck on duplicate labels.
            from automation import nodes
            root, parents = nodes(xml)
            for node in root.iter('node'):
                if node.get('package') != SPORTS or node.get('enabled') != 'true' or node.get('visible-to-user') == 'false':
                    continue
                resource = node.get('resource-id') or ''
                value = (node.get('text') or '').strip()
                matched = (value in texts or (node.get('content-desc') or '').strip() in texts) if texts else resource in ids
                if not matched:
                    continue
                control = node
                while control is not None and control.get('clickable') != 'true':
                    control = parents.get(control)
                if control is None or control.get('package') != SPORTS or control.get('enabled') != 'true':
                    continue
                bounds = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', control.get('bounds', ''))
                if not bounds:
                    continue
                left, top, right, bottom = map(int, bounds.groups())
                if right > left and bottom > top:
                    return ((left + right) // 2, (top + bottom) // 2)
            return None

    def open_records(self, ui):
        """Navigate home -> exercise page -> records without touching start buttons."""
        deadline = time.monotonic() + 300
        next_action = 0.0
        unknown_since = None
        backs = 0
        relaunched = False
        while time.monotonic() < deadline:
            self.check()
            try:
                xml = ui.snapshot()
            except Exception:
                self.wait(1)
                continue
            kind = self.page_kind(xml)
            if kind == 'workout':
                raise RuntimeError('检测到体育应用中有进行中的运动，不能进入“锻炼记录”；请先手动处理该运动')
            if kind == 'records':
                self.step('view_app', 'done', '体育应用已打开')
                self.step('view_records', 'done', '已打开体育应用“锻炼记录”页面，未开始运动')
                return
            if kind == 'login':
                self.step('view_app', 'running', '如出现登录页，请在模拟器中手动登录体育应用；程序不会输入账号密码')
                self.wait(2)
                continue
            if time.monotonic() < next_action:
                self.wait(1)
                continue
            if kind == 'exercise':
                position = self._clickable(xml, texts=('锻炼记录',))
                if position:
                    self.step('view_records', 'running', '正在进入“锻炼记录”页面…')
                    ui.tap(position)
                    next_action = time.monotonic() + 3
                    continue
            elif kind == 'home':
                position = self._clickable(xml, texts=('开始锻炼',))
                if position:
                    self.step('view_records', 'running', '正在打开“课外锻炼”…')
                    ui.tap(position)
                    next_action = time.monotonic() + 3
                    continue
            elif kind == 'tab':
                position = self._clickable(xml, texts=('主页',))
                if position:
                    ui.tap(position)
                    next_action = time.monotonic() + 3
                    continue
            # Give the app time to settle before using Back; never guess a tap on
            # a page that may contain the start-workout button.
            if unknown_since is None:
                unknown_since = time.monotonic()
            if time.monotonic() - unknown_since < 8:
                self.wait(1)
                continue
            if backs < 4:
                ui.back()
                backs += 1
                unknown_since = None
                self.wait(2)
                continue
            if not relaunched:
                ui.launch()
                relaunched = True
                backs = 0
                unknown_since = None
                self.wait(4)
                continue
            raise RuntimeError('未能进入体育应用“锻炼记录”页面；未开始运动，请检查应用当前页面后重试')
        raise RuntimeError('等待进入体育应用“锻炼记录”页面超时；未开始运动')

    def execute_view(self):
        try:
            require_desktop_context()
            config = self.state['config']
            version = config['sports_version']
            self.check()
            self.step('view_instance', 'running', '正在检查所选 Android 实例…')
            if not self.discover(config.get('mumu_home', '')):
                raise RuntimeError('未检测到 MuMu 安装，请先安装 MuMu 后重试')
            self.ensure_manager()
            engines = self.cli('main', 'engine', 'state').get('return', {})
            if not engines.get('12', {}).get('installed'):
                raise RuntimeError('未检测到 Android 12 引擎；请先在模拟器模式准备实例')
            with _CREATE_LOCK:
                devices = self.devices()
            self.index = str(int(config['instance']))
            device = next((item for item in devices if str(item.get('index')) == self.index), None)
            if device is None:
                raise RuntimeError('所选 Android实例 '+self.index+' 不存在，请重新检测后再试')
            if str(device.get('android_version', '')).split('.')[0] != '12':
                raise RuntimeError('看成绩模式仅支持 Android 12 实例')
            self.reserve_instance()
            self.state.update(resolved_instance=self.index, resolved_home=self.home,
                              resolved_created=device.get('created_timestamp'))
            self.save()
            if not device.get('is_process_started') or not device.get('is_android_started'):
                self.cli('control', '--vmindex', self.index, 'launch')
            deadline = time.monotonic() + 240
            while True:
                self.check()
                device = self.cli('info', '--vmindex', self.index)
                if device.get('is_android_started') and device.get('adb_host_ip') == '127.0.0.1':
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError('Android 实例启动超时')
                self.wait(1)
            self.serial = '127.0.0.1:' + str(device['adb_port'])
            run([Path(self.home) / 'nx_main/adb.exe', 'connect', self.serial], tracker=self.tracker, stage=self.stage())
            self.adb('wait-for-device', timeout=120)
            self.wait_user_unlocked(step_name='view_instance')
            self.step('view_instance', 'done', 'Android实例 ' + self.index + ' 已就绪')

            build = SPORT_BUILDS[version]
            self.step('view_compat', 'running', '正在核对体育应用版本…')
            exists = self.package(SPORTS)
            details = self.adb('shell', 'dumpsys', 'package', SPORTS).stdout if exists else ''
            current = sports_installation_matches(details, version, exists)
            if not current:
                if exists:
                    running = self.adb('shell', 'pidof', SPORTS, check=False).stdout.strip()
                    if running:
                        raise RuntimeError('体育应用版本与所选版本不一致；请先关闭模拟器中的体育应用后重试')
                apk = self.root / 'apps' / build['file']
                if not apk.exists():
                    raise RuntimeError('安装包缺失，请完整解压 ZIP：' + apk.name)
                self.step('view_compat', 'running', '正在安装/更新体育应用 ' + version + '，保留数据…')
                self.ps('install', '-MuMuHome', self.home, '-Serial', self.serial, '-Instance', self.index,
                        '-Apk', str(apk), '-Package', SPORTS, '-Hash', build['hash'],
                        '-Abi', build['abi'], timeout=600)
            if version == '1.2.1':
                sys.path.insert(0, str(self.root / 'mumu'))
                from startup_compat12 import prepare_startup
                prepare_startup(self.index, self.state['resolved_created'],
                                lambda: self.cli('info', '--vmindex', self.index), self.adb, self.check,
                                lambda text: self.step('view_compat', 'running', text))
                self.wait_user_unlocked(step_name='view_compat')
                self.step('view_compat', 'done', 'Android 12 兼容性补丁已加载')
            else:
                self.step('view_compat', 'skipped', '体育应用 1.1.0 无需 Android 12 兼容性补丁')

            self.step('view_app', 'running', '正在打开体育应用…')
            from automation import AdbUI
            from startup import wait_readable_startup
            def invoke(*args, timeout=10):
                result = run(args, timeout, check=False, tracker=self.tracker, stage=self.stage())
                if result.returncode:
                    raise subprocess.CalledProcessError(result.returncode, args, output=result.stdout, stderr=result.stderr)
                return result.stdout.strip()
            ui = AdbUI(Path(self.home) / 'nx_main/adb.exe', self.serial, invoke)
            try:
                ui.launch()
                wait_readable_startup(ui, self.check,
                                      lambda text: self.step('view_app', 'running', text), sleep=self.wait)
                self.open_records(ui)
            finally:
                ui.close()
            with self.lock:
                self.state.update(phase='complete', message='已打开体育应用“锻炼记录”页面，未开始运动')
                self.save()
        except Cancelled:
            with self.lock:
                self.state.update(phase='cancelled', message='已停止看成绩流程；未开始或修改运动')
                self.save()
        except Exception as exc:
            errors = str(exc)
            with self.lock:
                self.state.update(phase='failed', message=errors, error=errors)
                self.save()
            try:
                self.tracker.event('error', message=errors[:1000])
            except Exception:
                pass
        finally:
            self.release_instance()
            with self.lock:
                self.busy = False
                self.save()

    def stop_view(self):
        with self.lock:
            if self.busy:
                self.cancel.set()
                self.state['message'] = '正在停止看成绩流程…'
            elif self.state.get('phase') == 'paused':
                self.state.update(phase='cancelled', message='已停止看成绩流程；未开始或修改运动')
            self.save()
        return self.snapshot()

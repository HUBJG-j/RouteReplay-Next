"""Token-protected loopback desktop control panel; standard-library runtime only."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import urlparse, parse_qs
sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import atomic_json
from completion_calendar import history as calendar_history
from runtime_context import runtime_context
from profiles import Profiles, SettingsConflict
from protocol_engine.service import ProtocolService

VERSION = '1.3.1'


LATEST_COMPAT_ACTIONS = {
    'open': ('launch', '--start-vm'),
    'restore': ('revoke',),
    'status': ('status',),
}
LATEST_COMPAT_TIMEOUT = 600


def latest_compat_argv(root, action):
    """固定脚本与参数；调用方无法注入路径、serial 或实例号。"""
    script = (Path(root) / 'mumu' / 'startup_compat.py').resolve()
    return [sys.executable, str(script), *LATEST_COMPAT_ACTIONS[action]]


def latest_compat_response(root, data):
    """同步执行一次启动适配动作，返回 (HTTP 状态码, {ok, message, result})。"""
    body = {'ok': False, 'message': '', 'result': None}
    if not isinstance(data, dict):
        body['message'] = '请求体必须是 JSON 对象'
        return 400, body
    if set(data) != {'action'}:
        body['message'] = '只接受 action 一个字段；不接受路径、serial 或实例号'
        return 400, body
    action = data.get('action')
    if action not in LATEST_COMPAT_ACTIONS:
        body['message'] = 'action 必须是 open、restore 或 status'
        return 400, body
    try:
        completed = subprocess.run(
            latest_compat_argv(root, action), cwd=str(Path(root)),
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding='utf-8', errors='replace',
            timeout=LATEST_COMPAT_TIMEOUT, shell=False)
    except subprocess.TimeoutExpired:
        body['message'] = (
            '启动适配脚本超过 %d 秒未返回；客户端断开不影响已在服务端同步执行的'
            ' apply/rollback，请稍后在状态里确认实例 7。' % LATEST_COMPAT_TIMEOUT)
        return 504, body
    except OSError as error:
        body['message'] = '无法启动启动适配脚本：' + str(error)
        return 500, body
    result = None
    if completed.stdout.strip():
        try:
            result = json.loads(completed.stdout)
        except ValueError:
            result = None
    if not isinstance(result, dict):
        tail = (completed.stderr or completed.stdout or '').strip()[-800:]
        body['message'] = ('启动适配脚本未返回 JSON；exit=%s %s'
                           % (completed.returncode, tail)).strip()
        return 502, body
    body['result'] = result
    body['ok'] = bool(completed.returncode == 0 and result.get('ok'))
    if isinstance(result.get('code'), str):
        body['code'] = result['code']
    message = result.get('message')
    if not isinstance(message, str) or not message.strip():
        message = ('启动适配脚本执行失败，exit=%s' % completed.returncode
                   if completed.returncode else '启动适配脚本执行完成')
    body['message'] = message
    if completed.returncode != 0 or not body['ok']:
        body['ok'] = False
        return 409, body
    return 200, body


def make_server(root, data_dir, port=0):
    root = Path(root).resolve()
    profiles = Profiles(root, data_dir)
    protocols = ProtocolService(root, data_dir, profiles)
    workflow = profiles.get(profiles.names()[0]) if profiles.names() else None
    token = secrets.token_urlsafe(32)
    action_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def authorized(self):
            expected = '127.0.0.1:'+str(self.server.server_port)
            if self.headers.get('Host') != expected:
                return False
            if self.headers.get('Origin') not in (None, 'http://'+expected):
                return False
            return secrets.compare_digest(self.headers.get('Authorization', ''), 'Bearer '+token)

        def selected_workflow(self):
            name=self.selected_profile()
            if not name:
                raise ValueError('请先选择或新建独立配置')
            return profiles.get(name)

        def selected_profile(self):
            return parse_qs(urlparse(self.path).query).get('profile',[''])[0]

        def respond(self, status, value, mime='application/json; charset=utf-8'):
            content = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'strict-origin-when-cross-origin')
            self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers(); self.wfile.write(content)

        def do_GET(self):
            path = urlparse(self.path).path
            if path.startswith('/api/'):
                if not self.authorized():
                    self.respond(403, {'error': '本机访问令牌无效，请从 Start.cmd 重新打开'}); return
                try:
                    if path == '/api/gate':
                        self.respond(200, {'profiles':profiles.names(),'entries':profiles.overview(),'version':VERSION}); return
                    if path == '/api/ping':
                        self.respond(200, {'version': VERSION, 'root': str(root), 'runtime_context':runtime_context()}); return
                    if path == '/api/calendar':
                        self.respond(200, calendar_history(data_dir)); return
                    if path == '/api/processes':
                        rows = []
                        with profiles.lock:
                            for name in profiles.names():
                                for entry in profiles.workflows[name].tracker.running():
                                    rows.append({'profile': name, **entry})
                        self.respond(200, {'processes': rows}); return
                    workflow=self.selected_workflow()
                    if path == '/api/state':
                        self.respond(200, workflow.snapshot())
                    elif path == '/api/profiles':
                        self.respond(200, {'profiles':profiles.names(),'entries':profiles.overview(),'settings':profiles.settings(self.selected_profile())})
                    elif path == '/api/protocol/status':
                        self.respond(200, protocols.status(self.selected_profile()))
                    elif path == '/api/protocol/batch-status':
                        self.respond(200, {'batch': protocols.batch_status()})
                    elif path == '/api/scores/status':
                        self.respond(200, profiles.view(self.selected_profile()).snapshot())
                    elif path == '/api/diagnostics':
                        payload = workflow.diagnostics_snapshot()
                        payload['profile'] = self.selected_profile()
                        self.respond(200, payload)
                    elif path == '/api/batch-status':
                        query = parse_qs(urlparse(self.path).query)
                        request_id = query.get('request_id', [None])[0]
                        if request_id is not None and not re.fullmatch(r'[a-f0-9]{32}', request_id):
                            raise ValueError('批量启动请求编号无效')
                        self.respond(200, profiles.batch_status(request_id))
                    elif path == '/api/logs':
                        query = parse_qs(urlparse(self.path).query)
                        job = query.get('job', [''])[0]
                        filename = query.get('file', [''])[0]
                        if filename not in ('relay.log', 'relay.err', 'helper.log', 'helper.err', 'compat.ready'):
                            raise ValueError('不允许读取该日志文件')
                        if not re.fullmatch(r'[a-f0-9]{32}', job):
                            raise ValueError('任务编号无效')
                        folder = (workflow.data_dir/'jobs'/job).resolve()
                        if not folder.is_relative_to((workflow.data_dir/'jobs').resolve()):
                            raise ValueError('任务路径无效')
                        log_path = folder/filename
                        if not log_path.is_file():
                            raise ValueError('日志文件不存在')
                        text = log_path.read_text('utf-8', errors='replace')
                        self.respond(200, {'profile': self.selected_profile(), 'job': job, 'file': filename,
                                          'size': log_path.stat().st_size, 'tail': text[-12000:]})
                    elif path == '/api/bootstrap':
                        environment_error=''
                        try:
                            if not workflow.busy:
                                workflow.discover()
                            devices = workflow.devices()
                        except Exception as exc:
                            devices=[];environment_error=str(exc)
                        presets = json.loads((root/'examples/hust-presets.json').read_text('utf-8'))
                        self.respond(200, {'presets': presets, 'home': workflow.home, 'devices': devices, 'state': workflow.snapshot(),
                                          'profiles':profiles.names(),'entries':profiles.overview(),'settings':profiles.settings(self.selected_profile()),'environment_error':environment_error})
                    else:
                        self.respond(404, {'error': '接口不存在'})
                except Exception as exc:
                    self.respond(400, {'error': str(exc)})
                return
            resources = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'application/javascript; charset=utf-8'),
                         '/qrcode.js': ('qrcode.js', 'application/javascript; charset=utf-8'),
                         '/favicon.ico': ('favicon.ico', 'image/x-icon'), '/icon.png': ('icon.png', 'image/png'),
                         '/icon.ico': ('favicon.ico', 'image/x-icon')}
            if path not in resources:
                self.respond(404, {'error': '文件不存在'}); return
            leaf, mime = resources[path]
            self.respond(200, (root/'desktop'/leaf).read_bytes(), mime)

        def do_POST(self):
            if not self.authorized():
                self.respond(403, {'error': '访问被拒绝'}); return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 300000:
                    raise ValueError('请求大小无效')
                data = json.loads(self.rfile.read(length))
                path = urlparse(self.path).path
                if path == '/api/batch-start':
                    if not isinstance(data,dict) or set(data)!={'profiles','request_id'}:
                        raise ValueError('批量启动只接受配置列表和请求编号')
                    if not action_lock.acquire(blocking=False):
                        self.respond(409, {'error':'另一个启动操作正在进行，请稍后重试同一请求'});return
                    try:
                        if any(protocols.busy_for(name) for name in data['profiles'] if isinstance(name, str)):
                            raise ValueError('所选配置中有协议任务正在运行，未启动任何模拟器回放')
                        payload=profiles.batch_start(data['profiles'],data['request_id'])
                    finally:
                        action_lock.release()
                    self.respond(200 if payload['accepted'] else 409,payload);return
                if path == '/api/latest-compat':
                    if not action_lock.acquire(blocking=False):
                        self.respond(409, {'error':'启动适配操作正在进行，请等待完成'}); return
                    try:
                        if not profiles.can_quit():
                            self.respond(409, {'error':'请先停止所有配置的任务并确认清理完成，再操作新版启动适配'}); return
                        status, payload = latest_compat_response(root, data)
                    finally:
                        action_lock.release()
                    try:
                        self.respond(status, payload)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return
                if path == '/api/quit':
                    if not action_lock.acquire(blocking=False):
                        self.respond(409, {'error':'启动适配正在进行，请等待完成再退出'}); return
                    try:
                        if not profiles.can_quit() or not protocols.idle():
                            raise ValueError('请先停止所有配置的流程并等待桥接清理完成，再退出')
                        threading.Thread(target=self.server.shutdown, daemon=True).start()
                    finally:
                        action_lock.release()
                    self.respond(200, {'ok': True, 'message': '电脑控制程序已退出，可以关闭页面'}); return
                workflow=self.selected_workflow()
                if path.startswith('/api/scores/'):
                    name = self.selected_profile()
                    view = profiles.view(name)
                    if path == '/api/scores/start':
                        if not isinstance(data, dict) or set(data) != {'instance', 'sports_version'}:
                            raise ValueError('看成绩请求格式无效')
                        if not action_lock.acquire(blocking=False):
                            self.respond(409, {'error':'另一个启动操作正在进行，请稍后重试'}); return
                        try:
                            if workflow.busy:
                                raise ValueError('该配置的模拟器回放正在运行，不能同时看成绩')
                            if protocols.busy_for(name) or protocols.login_busy(name):
                                raise ValueError('该配置的协议任务或登录正在进行，不能同时看成绩')
                            settings = profiles.settings(name)
                            values = (settings.get('draft') or {}).get('values') or {}
                            view.start_view(data['instance'], data['sports_version'], values.get('mumu_home', ''))
                        finally:
                            action_lock.release()
                        self.respond(200, view.snapshot()); return
                    if path == '/api/scores/stop':
                        self.respond(200, view.stop_view()); return
                    raise ValueError('接口不存在')
                if path.startswith('/api/protocol/'):
                    name = self.selected_profile()
                    if path == '/api/protocol/login/start':
                        if not isinstance(data, dict): raise ValueError('登录请求格式无效')
                        self.respond(200, protocols.login_start(name, data.get('username',''), data.get('password',''))); return
                    elif path == '/api/protocol/login/answer':
                        if not isinstance(data, dict): raise ValueError('验证码请求格式无效')
                        self.respond(200, protocols.login_answer(name, data.get('id', 0), data.get('value',''))); return
                    elif path == '/api/protocol/login/cancel':
                        self.respond(200, protocols.login_cancel(name)); return
                    elif path == '/api/protocol/login/qr-start':
                        self.respond(200, protocols.login_qr_start(name)); return
                    elif path == '/api/protocol/logout':
                        self.respond(200, protocols.logout(name)); return
                    elif path == '/api/protocol/check':
                        self.respond(200, protocols.check(name)); return
                    elif path == '/api/protocol/preview':
                        self.respond(200, protocols.preview(name)); return
                    elif path == '/api/protocol/start':
                        protocols.start(name)
                        self.respond(200, protocols.status(name)); return
                    elif path == '/api/protocol/version':
                        if not isinstance(data, dict) or set(data) != {'version'}:
                            raise ValueError('切换版本请求格式无效')
                        self.respond(200, protocols.set_version(name, data['version'])); return
                    elif path == '/api/protocol/stop':
                        protocols.stop(name)
                        self.respond(200, protocols.status(name)); return
                    elif path == '/api/protocol/sensor-retry':
                        self.respond(200, protocols.retry_sensor(name)); return
                    elif path == '/api/protocol/batch-start':
                        if not isinstance(data, dict) or 'profiles' not in data:
                            raise ValueError('批量协议启动只接受配置列表')
                        self.respond(200, {'batch': protocols.batch_start(data['profiles'])}); return
                    else:
                        raise ValueError('接口不存在')
                if path == '/api/settings':
                    if protocols.busy_for(self.selected_profile()):
                        raise ValueError('协议任务进行中，不能保存配置')
                    expected=self.headers.get('If-Match')
                    if expected is not None:
                        if not expected.isdecimal():raise ValueError('配置修订号无效')
                        expected=int(expected)
                    saved=profiles.save_settings(self.selected_profile(),data,expected)
                    self.respond(200, {'settings':saved,'profiles':profiles.names(),'entries':profiles.overview()});return
                elif path in ('/api/start', '/api/new', '/api/resume'):
                    if not action_lock.acquire(blocking=False):
                        self.respond(409, {'error':'新版启动适配正在进行，请等待完成再开始任务'}); return
                    try:
                        if protocols.busy_for(self.selected_profile()):
                            raise ValueError('该配置的协议任务正在运行，不能同时启动模拟器回放')
                        if profiles.view_busy(self.selected_profile()):
                            raise ValueError('该配置正在使用看成绩模式，不能同时启动模拟器回放')
                        if path=='/api/resume':workflow.resume()
                        else:workflow.start(data, new=path == '/api/new')
                    finally:
                        action_lock.release()
                elif path == '/api/stop':
                    workflow.stop()
                else:
                    raise ValueError('接口不存在')
                self.respond(200, workflow.snapshot())
            except SettingsConflict as exc:
                self.respond(409, {'error': str(exc)})
            except Exception as exc:
                self.respond(400, {'error': str(exc)})

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    server.workflow, server.profiles, server.protocols, server.token = workflow, profiles, protocols, token
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--state-dir', type=Path)
    args = parser.parse_args()
    data_dir = args.state_dir or Path(os.environ['LOCALAPPDATA'])/'RouteReplay'/'desktop'
    server = make_server(args.root, data_dir)
    link = 'http://127.0.0.1:'+str(server.server_port)+'/#'+server.token
    record = data_dir/'host.json'
    atomic_json(record, {'url': link, 'port': server.server_port, 'token': server.token, 'version': VERSION, 'root': str(args.root.resolve())})
    try:
        server.serve_forever(poll_interval=.5)
    finally:
        server.server_close()
        record.unlink(missing_ok=True)


if __name__ == '__main__':
    main()

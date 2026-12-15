"""Startup-only compatibility for the verified Android 15 MuMu instance 7.

This module is deliberately NOT the route-replay bridge. It only:
  * checks the exact instance-7 identity and the verified shim hashes;
  * applies/removes the reviewed libnb startup shim when the user asks;
  * launches the already-installed official 1.2.1 APK without force-stopping,
    accepting agreements, logging in or starting an exercise.

The GNSS/renderer route bridge remains Android 12 only. It is not enabled,
reused or claimed here. See compat/README.md for the integration contract.
"""
from pathlib import Path
import argparse
import json
import os
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from compat import safety_common as safety

COMPAT = PROJECT_ROOT / 'compat'
MANAGER = COMPAT / 'manage_test_shim.py'
SHIM_FILE = COMPAT / 'shim' / 'libmumucompat.so'
CANDIDATE = json.loads((COMPAT / 'final-candidate.json').read_text('utf8'))
SHIM_SHA = CANDIDATE['sha256']
STOCK_SHA = '1afe50941171be61a7190eb99306c0a8eb95ac76023a10a3037317a5dafb683a'
HOUDINI_SHA = 'b0132bc4c7c6351d6daecae51c19fb779408f0e34432310f13c48cb75c034f4d'
APK_SHA = 'f2a2b88c081bbb71a29e435fcd1f183d407fa64b896308678978aa7acb570590'
APK_VERSION = '1.2.1'
TARGET = '/system/lib64/libnb.so'
HOUDINI = '/system/lib64/libhoudini.so'
STAGE_DIR = '/data/local/mumu-ptrace-stage'
STAGE_FILE = STAGE_DIR + '/libnb.original.so'
PACKAGE = 'net.crigh.hzkjsport'
SPLASH_ACTIVITY = PACKAGE + '/net.crigh.cgsport.ui.activity.HzkjSplashActivity'
WELCOME_ACTIVITY = PACKAGE + '/net.crigh.cgsport.ui.activity.WelcomeActivity'
CREATE_NO_WINDOW = 0x08000000

ROUTE_REASON = (
    'Android 15 route/GNSS bridge is not supported by the existing 0.8.7 '
    'console: mumu/gnss.js hardcodes libRenderer.dll offsets verified only on '
    'MuMu 6.8.14/6.8.19 Android 12; mumu/renderer-builds.json contains only '
    'Android 12 renderer hashes; MuMuHost.ps1 Get-RouteRendererBuild reads '
    'nx_device/12.0/device/libRenderer.dll; mumu/relay.py requires '
    'android_version 12.0 and ro.build.version.release 12; desktop/core.py '
    'devices(), engine install, instance create and the execute() gate all '
    'require Android 12. The verified Android 15 shim only repairs libnb '
    'native-bridge startup; it provides no GNSS or sensor injection. Never '
    'label this startup test as Android 15 route support.'
)

EXIT_CODES = {
    'ok': 0,
    'capabilities': 0,
    'adapted': 0,
    'already_running': 0,
    'instance_stopped': 11,
    'needs_apply': 10,
    'needs_reapply': 10,
    'app_running': 12,
    'transport_mismatch': 13,
    'apk_missing': 14,
    'apk_mismatch': 21,
    'unknown_bridge': 15,
    'launch_failed': 16,
    'apply_failed': 17,
    'manager_failed': 17,
    'busy': 18,
    'instance_error': 19,
    'state_error': 20,
    'internal_error': 1,
}


def _result(ok, code, message, **extra):
    value = {
        'ok': bool(ok),
        'code': code,
        'message': message,
        'scope': 'startup-only',
        'startup_only': True,
        'route_bridge_supported': False,
        'android15_route_bridge': False,
        'route_bridge_reason': ROUTE_REASON,
    }
    value.update(extra)
    return value


def capabilities():
    """Static contract for the main console/UI; no device or adb access."""
    return {
        'ok': True,
        'code': 'capabilities',
        'message': '启动适配仅让已安装的官方 1.2.1 在 Android 15 实例 7 上启动；不是路线回放/GNSS 桥。',
        'scope': 'startup-only',
        'startup_only': True,
        'route_bridge_supported': False,
        'android15_route_bridge': False,
        'route_bridge_reason': ROUTE_REASON,
        'tested_device': {
            'instance_index': '7',
            'created_timestamp': safety.EXPECTED_CREATED,
            'android_version': safety.EXPECTED_ANDROID,
            'adb_port': safety.EXPECTED_ADB_PORT,
            'serial': safety.SERIAL,
            'scope': 'blank Android 15 instance 7 only',
        },
        'guards': {
            'shim_sha256': SHIM_SHA,
            'stock_libnb_sha256': STOCK_SHA,
            'houdini_sha256': HOUDINI_SHA,
            'apk_sha256': APK_SHA,
            'apk_version': APK_VERSION,
            'stage_dir': STAGE_DIR,
        },
        'operations': {
            'status': '只读检查实例/适配/应用状态；不 root、不重启、不 force-stop',
            'apply': 'APK 须匹配 1.2.1；应用已验收 shim；仅在应用未运行时重启 Android framework；不安装 APK、不启动应用',
            'launch': 'APK 须匹配 1.2.1；原版 libnb 时先自动应用 shim（应用须关闭）再启动；已适配时只启动；不 force-stop、不重启、不点协议/登录/起跑',
            'revoke': '撤销适配并恢复原 libnb；仅在应用未运行时重启 framework',
            'protocol_gate': 'apply/revoke 只允许已测 36/36 或本机 MuMu 官方 adb 1.0.41/41 精确匹配；其他协议只读提示，不猜偏移。',
        },
        'python_api': [
            'status_snapshot()',
            'apply_adaptation(start_vm=False)',
            'open_latest(start_vm=False)',
            'revoke_adaptation()',
            'capabilities()',
        ],
        'cli': 'python mumu/startup_compat.py {status|apply|launch|revoke|doctor} [--start-vm]',
        'exit_codes': EXIT_CODES,
    }


def _transport_view():
    try:
        transport = safety.resolve_transport()
    except Exception as error:
        return None, str(error)
    return {
        'endpoint': transport['endpoint'],
        'server_protocol': transport['server_protocol'],
        'client_protocol': transport['client_protocol'],
        'client_name': transport['client_name'],
        'client_path': transport['client_path'],
        'verified': transport['verified'],
        'mutation_allowed': transport['mutation_allowed'],
        'transport_mode': transport['transport_mode'],
        'device_validated': transport['device_validated'],
        'client_version': transport['client_version'],
        'official_mumu_client': transport['official_mumu_client'],
        'tested_protocol': transport['tested_protocol'],
        'serial': transport['serial'],
        'policy': 'Never starts, restarts or kills the adb server. 41/41 '
                  'mutations require the local MuMu bundled adb 1.0.41 exact '
                  'match and are not device-validated here.',
    }, None


def _instance_view(info):
    if not info:
        return None
    return safety.instance_view(info)


def _staging_lines():
    lines = []
    for path in (STAGE_DIR.rsplit('/', 1)[0], STAGE_DIR, STAGE_FILE):
        text = safety.run_adb('shell', 'ls', '-l', '-d', '-n', path,
                              check=False, timeout=10).strip()
        lines.append({'path': path, 'line': text})
    return lines


def _ctor_lines():
    text = safety.ctor_log()
    initialized = []
    failed = []
    for line in text.splitlines():
        if 'NativeBridge wrapper initialized' in line:
            initialized.append(line)
        if ('could not load original callbacks' in line
                or 'Could not resolve loaded translator interface' in line):
            failed.append(line)
    return initialized[-1:], failed[-1:]


def _device_state(info):
    """Read-only snapshot. Never roots, restarts or force-stops anything."""
    safety.assert_instance(info, require_running=True)
    safety.reconnect()
    bridge = safety.sha256(TARGET)
    houdini = safety.sha256(HOUDINI)
    state = {
        'running': True,
        'bridge_hash': bridge,
        'houdini_hash': houdini,
        'houdini_ok': houdini == HOUDINI_SHA,
        'apk_installed': False,
        'app_running': False,
        'app_pids': [],
        'top_activity': '',
        'shim_in_zygote_maps': False,
        'warnings': [],
    }
    path_text = safety.run_adb('shell', 'pm', 'path', PACKAGE,
                               check=False, timeout=12)
    if 'package:' in path_text:
        apk_path = path_text.split('package:', 1)[1].splitlines()[0].strip()
        state['apk_installed'] = True
        state['apk_path'] = apk_path
        try:
            state['apk_hash'] = safety.sha256(apk_path)
        except Exception as error:
            state['apk_hash'] = ''
            state['warnings'].append('APK hash unreadable: ' + str(error))
        details = safety.run_adb('shell', 'dumpsys', 'package', PACKAGE,
                                 check=False, timeout=15)
        version = re.search(r'versionName=([^\s]+)', details)
        abi = re.search(r'primaryCpuAbi=([^\s]+)', details)
        state['apk_version'] = version.group(1) if version else ''
        state['apk_abi'] = abi.group(1) if abi else ''
    else:
        state['apk_path'] = ''
        state['apk_hash'] = ''
        state['apk_version'] = ''
        state['apk_abi'] = ''
    state['app_pids'] = safety.app_pids()
    state['app_running'] = bool(state['app_pids'])
    state['top_activity'] = safety.top_activity()
    try:
        state['staging'] = _staging_lines()
    except Exception as error:
        state['staging'] = [{'error': str(error)}]
    try:
        state['mountinfo'] = safety.run_adb(
            'shell',
            "cat /proc/1/mountinfo | grep -E ' /system/lib64/(libnb|libhoudini).so '",
            check=False, timeout=12).strip()
    except Exception as error:
        state['mountinfo'] = ''
        state['warnings'].append('mountinfo unreadable: ' + str(error))
    try:
        maps = safety.zygote_maps()
        state['shim_in_zygote_maps'] = 'libmumucompat.so' in maps
    except Exception as error:
        state['warnings'].append('zygote maps unreadable: ' + str(error))
    initialized, failed = _ctor_lines()
    state['ctor_initialized'] = initialized[-1] if initialized else ''
    state['ctor_failed'] = failed[-1] if failed else ''
    if state['ctor_failed']:
        state['loaded'] = False
    elif state['shim_in_zygote_maps'] or state['ctor_initialized']:
        state['loaded'] = True
    else:
        state['loaded'] = None
    if bridge == SHIM_SHA:
        state['state'] = 'adapted' if state['loaded'] is not False else 'mounted_not_loaded'
    elif bridge == STOCK_SHA:
        state['state'] = 'stock'
    else:
        state['state'] = 'unknown_bridge'
    state['adapted'] = bridge == SHIM_SHA
    state['needs_apply'] = bridge == STOCK_SHA
    state['apk_matches'] = state.get('apk_hash') == APK_SHA
    state['apk_version_matches'] = state.get('apk_version') == APK_VERSION
    state['apk_ok'] = bool(state['apk_installed']
                           and state['apk_matches']
                           and state['apk_version_matches'])
    if not state['houdini_ok']:
        state['warnings'].append('Houdini hash changed; refusing mutations.')
    if state['apk_installed'] and not state['apk_ok']:
        state['warnings'].append(
            'Installed APK hash/version differs from the verified 1.2.1 APK: '
            'version=%s hash=%s.' % (state.get('apk_version'),
                                     state.get('apk_hash')))
    return state


def _state_or_error(info):
    try:
        return _device_state(info), None
    except Exception as error:
        return None, str(error)


def _compact(report):
    if not isinstance(report, dict):
        return report
    drop = {'log', 'rollback_log', 'zygote_maps', 'mountinfo',
            'initial_shell', 'phases'}
    return {key: value for key, value in report.items() if key not in drop}


def _run_manager(action, name, expected=None):
    command = [sys.executable, str(MANAGER), action, '--name', name]
    if expected:
        command += ['--expected-shim-sha', expected, '--shim-file', str(SHIM_FILE)]
    output = ''
    ok = True
    root_identity = ''
    cleanup_error = ''
    root_attempted = False
    try:
        # 先标记清理责任：adb root 可能已生效，身份轮询超时也必须 finally unroot。
        root_attempted = True
        root_identity = safety.set_adb_root(True)
        if not str(root_identity or '').strip().startswith('uid=0'):
            raise safety.SafetyError(
                'root 后 shell 身份不是 uid=0: ' + str(root_identity))
        output = safety.run(*command, timeout=320)
    except (safety.SafetyError, subprocess.SubprocessError, OSError) as error:
        ok = False
        output = str(error)
    finally:
        if root_attempted:
            try:
                safety.set_adb_root(False)
                identity = safety.shell_identity()
                if not str(identity or '').strip().startswith('uid=2000'):
                    raise safety.SafetyError(
                        'unroot 后 shell 身份不是 uid=2000: ' + str(identity))
            except Exception as error:
                cleanup_error = '恢复普通 uid 失败：' + str(error)
                ok = False
    if cleanup_error:
        output = ((output + '\n') if output else '') + cleanup_error
    report_path = COMPAT / (name + '.json')
    report = {}
    if report_path.exists():
        try:
            report = json.loads(report_path.read_text('utf8'))
        except Exception:
            report = {}
    if not isinstance(report, dict):
        report = {'manager_report': report}
    report['manager_ok'] = ok
    report['root_attempted'] = root_attempted
    report['root_identity'] = str(root_identity)
    if cleanup_error:
        report['cleanup_error'] = cleanup_error
    report['manager_output'] = output[-4000:]
    return ok, _compact(report)


def status_snapshot():
    """Read-only status; safe to call from the UI at any time."""
    transport, transport_error = _transport_view()
    try:
        info = safety.read_instance_info()
        safety.assert_instance(info, require_running=False)
    except Exception as error:
        if transport_error:
            return _result(
                False, 'transport_mismatch',
                'ADB 通道未就绪且读取实例 7 失败：' + str(error) + '；' + transport_error,
                transport=None, instance=None)
        return _result(
            False, 'instance_error', '实例 7 守卫失败：' + str(error),
            transport=transport, instance=None)
    view = _instance_view(info)
    if not view['running']:
        warnings = []
        if transport_error:
            warnings.append('当前 5037 尚未启动 ADB 服务；点击“打开已适配新版（7号）”时将自动按已验证客户端启动。')
        return _result(
            True, 'instance_stopped',
            '实例 7 当前未启动；镜像重启后启动适配会被清除，需重新应用。',
            transport=transport, instance=view, adapted=False,
            needs_apply=True, app_running=False, warnings=warnings)
    if transport_error:
        return _result(
            False, 'transport_mismatch',
            'ADB 通道探测失败；status 只读检查不会启动或重启 server。' + transport_error,
            transport=None, instance=view)
    state, state_error = _state_or_error(info)
    if state_error:
        return _result(
            False, 'state_error', '读取实例 7 状态失败：' + state_error,
            transport=transport, instance=view)
    warnings = list(state.get('warnings') or [])
    if not transport['verified']:
        warnings.append(
            'ADB 当前为 %s/%s；apply/rollback 只允许已测 36/36，或本机 MuMu '
            '官方 adb 1.0.41 与 server 41 精确匹配；本模块不会重启 server。' % (
                transport['server_protocol'], transport['client_protocol']))
    elif transport.get('transport_mode') == 'official-mumu-adb41':
        warnings.append(
            '当前是本机 MuMu 官方 adb 1.0.41 与 server 41 精确匹配；该传输'
            '未在本机实机验证，仅按标准 ADB 协议执行，由用户测试。')
    return _result(
        True, 'adapted' if state['adapted'] else 'needs_apply',
        '实例 7 已启动。' + (
            '启动适配已挂载。' if state['adapted']
            else '当前是原版 libnb，需要先应用启动适配。'),
        transport=transport, instance=view, state=state,
        adapted=state['adapted'], needs_apply=state['needs_apply'],
        app_running=state['app_running'], warnings=warnings,
        apk_version=state.get('apk_version'), apk_hash=state.get('apk_hash'),
        top_activity=state.get('top_activity'))


def _ensure_running(start_vm, action):
    info = safety.read_instance_info()
    safety.assert_instance(info, require_running=False)
    if safety.instance_view(info)['running']:
        safety.assert_instance(info, require_running=True)
        return info, None
    if not start_vm:
        return None, _result(
            False, 'instance_stopped',
            '实例 7 当前未启动。请显式启动实例后再' + action +
            '；本模块不会在未授权时启动虚拟机。',
            instance=_instance_view(info))
    try:
        info = safety.start_instance()
    except Exception as error:
        return None, _result(
            False, 'instance_error', '启动实例 7 失败：' + str(error),
            instance=_instance_view(info))
    return info, None


def _apk_gate(state, info):
    """Reject a missing or mismatched APK before apply/launch; no writes."""
    if not state.get('apk_installed'):
        return _result(
            False, 'apk_missing',
            '实例 7 未安装官方 APK，拒绝执行启动适配操作。',
            instance=_instance_view(info), state=state)
    if not state.get('apk_matches') or not state.get('apk_version_matches'):
        return _result(
            False, 'apk_mismatch',
            '实例 7 的 APK 与已验收官方 1.2.1 不一致（versionName 或 hash）；'
            '只读拒绝，未做任何修改。当前 version=' +
            str(state.get('apk_version') or 'unknown') + '。',
            instance=_instance_view(info), state=state)
    return None


def apply_adaptation(start_vm=False):
    """Apply only the verified startup shim; no APK install, no app launch."""
    try:
        safety.ensure_adb_server()
    except Exception as error:
        return _result(False, 'transport_mismatch', '准备 ADB 服务失败：' + str(error))
    info, failure = _ensure_running(start_vm, '应用启动适配')
    if failure:
        return failure
    try:
        state = _device_state(info)
    except Exception as error:
        return _result(False, 'state_error', '读取实例 7 状态失败：' + str(error),
                       instance=_instance_view(info))
    gate = _apk_gate(state, info)
    if gate is not None:
        return gate
    if state['app_running']:
        return _result(
            False, 'app_running',
            '应用正在运行，拒绝应用适配；不会 force-stop。请先在模拟器里关闭应用。',
            instance=_instance_view(info), state=state, adapted=state['adapted'])
    if not state['houdini_ok']:
        return _result(False, 'state_error', 'Houdini 原版 hash 不匹配，拒绝修改。',
                       instance=_instance_view(info), state=state)
    if state['bridge_hash'] == SHIM_SHA and state['loaded'] is not False:
        return _result(
            True, 'adapted',
            '实例 7 已处于启动适配状态；只读确认，不重复挂载或重启。',
            instance=_instance_view(info), state=state, adapted=True)
    if state['bridge_hash'] not in (STOCK_SHA, SHIM_SHA):
        return _result(
            False, 'unknown_bridge',
            'libnb 既不是原版也不是已验收候选；拒绝修改。当前 ' +
            state['bridge_hash'],
            instance=_instance_view(info), state=state)
    if not SHIM_FILE.is_file():
        return _result(False, 'internal_error', '包内 shim 文件缺失：' + str(SHIM_FILE))
    import hashlib
    if hashlib.sha256(SHIM_FILE.read_bytes()).hexdigest() != SHIM_SHA:
        return _result(False, 'internal_error', '包内 shim hash 不匹配，拒绝应用。')
    try:
        safety.preflight(require_verified=True)
    except Exception as error:
        return _result(
            False, 'transport_mismatch',
            'ADB 通道既不是已测 36/36，也不是本机 MuMu 官方 adb 1.0.41/41 '
            '精确匹配；拒绝修改启动适配（不会重启 server）：' +
            str(error), instance=_instance_view(info), state=state)
    try:
        with safety.exclusive_test_lock():
            ok, pre = _run_manager('rollback', 'startup-pre-apply')
            if not ok:
                return _result(False, 'manager_failed', '预回滚失败；未继续应用。',
                               instance=_instance_view(info), manager=pre)
            ok, applied = _run_manager('apply', 'startup-apply', SHIM_SHA)
            if not ok:
                return _result(False, 'apply_failed', '应用启动适配失败。',
                               instance=_instance_view(info), manager=applied)
            state = _device_state(info)
    except safety.LockBusy as error:
        return _result(False, 'busy', str(error))
    except Exception as error:
        return _result(False, 'apply_failed', '应用启动适配失败：' + str(error),
                       instance=_instance_view(info))
    if state['bridge_hash'] != SHIM_SHA:
        return _result(False, 'apply_failed', '应用后 libnb hash 未变为验收候选。',
                       instance=_instance_view(info), state=state, manager=applied)
    return _result(
        True, 'adapted',
        '启动适配已应用；应用仍保持关闭。请再点击“打开最新版测试”启动 1.2.1。',
        instance=_instance_view(info), state=state, adapted=True,
        manager=applied)


def open_latest(start_vm=False):
    """Launch the installed APK; apply the shim first when it is stock."""
    try:
        safety.ensure_adb_server()
    except Exception as error:
        return _result(False, 'transport_mismatch', '准备 ADB 服务失败：' + str(error))
    info, failure = _ensure_running(start_vm, '打开最新版测试')
    if failure:
        return failure
    try:
        state = _device_state(info)
    except Exception as error:
        return _result(False, 'state_error', '读取实例 7 状态失败：' + str(error),
                       instance=_instance_view(info))
    gate = _apk_gate(state, info)
    if gate is not None:
        return gate
    if state['bridge_hash'] == STOCK_SHA:
        if state['app_running']:
            return _result(
                False, 'app_running',
                '实例 7 仍是原版 libnb，应用已在运行；不会 force-stop。'
                '请先关闭应用，再点击“打开最新版测试”，脚本会自动应用适配。',
                instance=_instance_view(info), state=state, adapted=False)
        applied = apply_adaptation(start_vm=start_vm)
        applied_summary = {key: applied.get(key)
                           for key in ('ok', 'code', 'message')}
        if not applied.get('ok'):
            return _result(
                False, applied.get('code') or 'needs_apply',
                '实例 7 当前是原版 libnb；自动应用启动适配失败：' +
                str(applied.get('message') or ''),
                instance=_instance_view(info), state=state, adapted=False,
                apply=applied_summary)
        try:
            info = safety.read_instance_info()
            safety.assert_instance(info, require_running=True)
            state = _device_state(info)
        except Exception as error:
            return _result(
                False, 'state_error',
                '自动应用后读取实例 7 状态失败：' + str(error),
                apply=applied_summary)
        if state['bridge_hash'] != SHIM_SHA:
            return _result(
                False, 'needs_apply',
                '自动应用后 libnb 仍未变为已验收候选；拒绝启动测试。',
                instance=_instance_view(info), state=state,
                apply=applied_summary)
    if state['bridge_hash'] != SHIM_SHA:
        return _result(
            False, 'unknown_bridge',
            'libnb 不是已验收候选；拒绝启动测试。当前 ' + state['bridge_hash'],
            instance=_instance_view(info), state=state)
    if state['loaded'] is False:
        return _result(
            False, 'needs_reapply',
            '适配已挂载但当前 zygote 未加载 shim；请撤销后重新应用。',
            instance=_instance_view(info), state=state, adapted=True)
    if state['app_running']:
        return _result(
            True, 'already_running',
            '应用已在运行；只读确认，未 force-stop、未重启。',
            instance=_instance_view(info), state=state,
            adapted=True, pid=state['app_pids'],
            top_activity=state['top_activity'])
    try:
        with safety.exclusive_test_lock():
            state = _device_state(info)
            gate = _apk_gate(state, info)
            if gate is not None:
                return gate
            if state['app_running']:
                return _result(
                    True, 'already_running',
                    '应用已在运行；只读确认，未 force-stop、未重启。',
                    instance=_instance_view(info), state=state,
                    adapted=True, pid=state['app_pids'],
                    top_activity=state['top_activity'])
            if state['bridge_hash'] != SHIM_SHA:
                return _result(
                    False, 'needs_apply',
                    '适配状态在启动前发生变化；请重新应用。',
                    instance=_instance_view(info), state=state)
            launch_output = safety.run_adb(
                'shell', 'am', 'start', '-W', '-n', SPLASH_ACTIVITY,
                check=False, timeout=40)
            deadline = time.monotonic() + 20
            pids = []
            activity = ''
            while time.monotonic() < deadline:
                pids = safety.app_pids()
                activity = safety.top_activity()
                if pids:
                    break
                time.sleep(0.5)
    except safety.LockBusy as error:
        return _result(False, 'busy', str(error))
    except Exception as error:
        return _result(False, 'launch_failed', '启动最新版失败：' + str(error),
                       instance=_instance_view(info))
    if not pids:
        return _result(
            False, 'launch_failed',
            'am start 后未观察到应用进程；未 force-stop、未重试起跑。',
            instance=_instance_view(info), state=state,
            launch_output=launch_output)
    return _result(
        True, 'ok',
        '已启动官方 1.2.1；未点击协议、未登录、未起跑。',
        instance=_instance_view(info), state=state, adapted=True,
        pid=pids, top_activity=activity, launch_output=launch_output,
        agreement_handled=False)


def revoke_adaptation():
    """Restore the original libnb; never force-stops a running app."""
    try:
        info = safety.read_instance_info()
        safety.assert_instance(info, require_running=False)
    except Exception as error:
        return _result(False, 'instance_error', '实例 7 守卫失败：' + str(error))
    view = _instance_view(info)
    if not view['running']:
        return _result(
            True, 'instance_stopped',
            '实例 7 未启动；镜像重启已清除临时挂载，无需撤销。',
            instance=view, adapted=False)
    try:
        safety.ensure_adb_server()
        state = _device_state(info)
    except Exception as error:
        return _result(False, 'state_error', '读取实例 7 状态失败：' + str(error),
                       instance=view)
    if state['app_running']:
        return _result(
            False, 'app_running',
            '应用正在运行，拒绝撤销；不会 force-stop。请先关闭应用。',
            instance=view, state=state, adapted=state['adapted'])
    if state['bridge_hash'] == STOCK_SHA:
        return _result(
            True, 'ok',
            '当前已是原版 libnb，无需撤销；未重启 framework。',
            instance=view, state=state, adapted=False)
    if state['bridge_hash'] != SHIM_SHA:
        return _result(
            False, 'unknown_bridge',
            'libnb 不是已验收候选；拒绝撤销未知内容。',
            instance=view, state=state)
    try:
        safety.preflight(require_verified=True)
    except Exception as error:
        return _result(
            False, 'transport_mismatch',
            'ADB 通道既不是已测 36/36，也不是本机 MuMu 官方 adb 1.0.41/41 '
            '精确匹配；拒绝修改启动适配（不会重启 server）：' +
            str(error), instance=view, state=state)
    try:
        with safety.exclusive_test_lock():
            ok, report = _run_manager('rollback', 'startup-revoke')
            if not ok:
                return _result(False, 'manager_failed', '撤销适配失败。',
                               instance=view, manager=report)
            state = _device_state(info)
    except safety.LockBusy as error:
        return _result(False, 'busy', str(error))
    except Exception as error:
        return _result(False, 'manager_failed', '撤销适配失败：' + str(error),
                       instance=view)
    if state['bridge_hash'] != STOCK_SHA:
        return _result(False, 'manager_failed', '撤销后 libnb 未恢复原版 hash。',
                       instance=view, state=state, manager=report)
    return _result(True, 'ok', '启动适配已撤销，原版 libnb 已恢复。',
                   instance=view, state=state, adapted=False, manager=report)


def doctor(check_transport=False):
    """Offline self-check of hashes, guards and optional host-only transport."""
    import hashlib
    checks = []

    def check(name, condition, detail=''):
        checks.append({'name': name, 'ok': bool(condition), 'detail': detail})
        return bool(condition)

    check('python_executable', bool(sys.executable), sys.executable)
    check('python_version', sys.version_info >= (3, 8), sys.version.split()[0])
    check('manager_exists', MANAGER.is_file(), str(MANAGER))
    check('shim_exists', SHIM_FILE.is_file(), str(SHIM_FILE))
    if SHIM_FILE.is_file():
        data = SHIM_FILE.read_bytes()
        check('shim_bytes', len(data) == CANDIDATE['bytes'], str(len(data)))
        check('shim_sha256', hashlib.sha256(data).hexdigest() == SHIM_SHA)
        check('shim_embeds_stage_path',
              (STAGE_FILE.encode('utf8') + b'\0') in data)
    check('candidate_sha_matches', CANDIDATE['sha256'] == SHIM_SHA)
    check('stock_sha_constant', len(STOCK_SHA) == 64)
    check('houdini_sha_constant', len(HOUDINI_SHA) == 64)
    check('apk_sha_constant', len(APK_SHA) == 64)
    good = {'created_timestamp': safety.EXPECTED_CREATED,
            'android_version': safety.EXPECTED_ANDROID,
            'is_process_started': True, 'is_android_started': True,
            'adb_host_ip': '127.0.0.1', 'adb_port': safety.EXPECTED_ADB_PORT}
    try:
        safety.assert_instance(dict(good), require_running=True)
        guard_ok = True
    except Exception:
        guard_ok = False
    check('instance_guard_accepts_exact_7', guard_ok)
    for field, value in (('created_timestamp', 1),
                         ('android_version', '12.0'),
                         ('adb_port', 5037)):
        bad = dict(good)
        bad[field] = value
        rejected = False
        try:
            safety.assert_instance(bad, require_running=True)
        except Exception:
            rejected = True
        check('instance_guard_rejects_' + field, rejected)
    if check_transport:
        try:
            transport = safety.resolve_transport()
            check('transport_resolved', True,
                  '%s/%s %s' % (transport['server_protocol'],
                                transport['client_protocol'],
                                transport['client_path']))
            check('transport_server_is_tested_36',
                  transport['verified'],
                  'verified=%s' % transport['verified'])
        except Exception as error:
            check('transport_resolved', False, str(error))
    ok = all(item['ok'] for item in checks)
    return _result(
        ok, 'ok' if ok else 'internal_error',
        '自检通过。' if ok else '自检失败，详见 checks。',
        checks=checks, capabilities=capabilities())


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Android 15 startup-only compatibility for MuMu instance 7 '
                    '(not the Android 12 route/GNSS bridge).')
    sub = parser.add_subparsers(dest='action')
    sub.add_parser('capabilities', help='print the static integration contract')
    sub.add_parser('status', help='read-only instance/adapter status')
    apply_parser = sub.add_parser('apply', help='apply the verified startup shim')
    apply_parser.add_argument('--start-vm', action='store_true',
                              help='start instance 7 explicitly if it is stopped')
    launch_parser = sub.add_parser('launch', help='open the installed 1.2.1 APK')
    launch_parser.add_argument('--start-vm', action='store_true',
                               help='start instance 7 explicitly if it is stopped')
    sub.add_parser('revoke', help='restore the original libnb')
    doctor_parser = sub.add_parser('doctor', help='offline package self-check')
    doctor_parser.add_argument('--transport', action='store_true',
                               help='also probe the existing ADB server (host only)')
    args = parser.parse_args(argv)
    action = args.action or 'capabilities'
    try:
        if action == 'capabilities':
            result = capabilities()
        elif action == 'status':
            result = status_snapshot()
        elif action == 'apply':
            result = apply_adaptation(start_vm=args.start_vm)
        elif action == 'launch':
            result = open_latest(start_vm=args.start_vm)
        elif action == 'revoke':
            result = revoke_adaptation()
        elif action == 'doctor':
            result = doctor(check_transport=args.transport)
        else:
            result = _result(False, 'internal_error', 'Unknown action: ' + action)
    except safety.LockBusy as error:
        result = _result(False, 'busy', str(error))
    except Exception as error:
        result = _result(False, 'internal_error', repr(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result['ok']:
        return 0
    return EXIT_CODES.get(result['code'], 1)


if __name__ == '__main__':
    sys.exit(main())

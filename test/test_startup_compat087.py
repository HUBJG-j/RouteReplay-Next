"""Offline unit tests for 0.8.7 Android 15 instance 7 startup compatibility."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'desktop') not in sys.path:
    sys.path.insert(0, str(ROOT / 'desktop'))

from compat import safety_common as safety
from mumu import startup_compat
import server


class StartupCompat087Tests(unittest.TestCase):
    def test_offline_doctor_passes(self):
        result = startup_compat.doctor(check_transport=False)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['code'], 'ok')
        self.assertFalse(result['route_bridge_supported'])

    def test_status_reports_stopped_instance_even_without_adb_server(self):
        stopped_info = {
            'index': '7',
            'name': 'MuMu安卓设备-7',
            'created_timestamp': safety.EXPECTED_CREATED,
            'android_version': safety.EXPECTED_ANDROID,
            'is_process_started': False,
            'is_android_started': False,
        }
        with patch.object(safety, 'resolve_transport', side_effect=safety.SafetyError('5037 closed')), \
             patch.object(safety, 'read_instance_info', return_value=stopped_info):
            snap = startup_compat.status_snapshot()
        self.assertTrue(snap['ok'])
        self.assertEqual(snap['code'], 'instance_stopped')
        self.assertTrue(snap['needs_apply'])
        self.assertFalse(snap['adapted'])

    def test_latest_compat_http_contract(self):
        for bad in ([], {}, {'action': 'open', 'serial': 'x'}, {'action': 'bad'}):
            code, body = server.latest_compat_response(ROOT, bad)
            self.assertEqual(code, 400)
            self.assertFalse(body['ok'])

        argv = server.latest_compat_argv(ROOT, 'open')
        self.assertEqual(argv[2:], ['launch', '--start-vm'])

        proc_fail = subprocess.CompletedProcess(
            argv, 12, stdout=json.dumps({'ok': False, 'code': 'app_running', 'message': '请先关闭应用'}), stderr='')
        with patch('server.subprocess.run', return_value=proc_fail):
            code, body = server.latest_compat_response(ROOT, {'action': 'restore'})
        self.assertEqual(code, 409)
        self.assertFalse(body['ok'])
        self.assertEqual(body['code'], 'app_running')
        self.assertEqual(body['message'], '请先关闭应用')

        with patch('server.subprocess.run', side_effect=subprocess.TimeoutExpired(argv, 600)):
            code, body = server.latest_compat_response(ROOT, {'action': 'open'})
        self.assertEqual(code, 504)
        self.assertFalse(body['ok'])

        proc_bad = subprocess.CompletedProcess(argv, 1, stdout='not-json', stderr='err')
        with patch('server.subprocess.run', return_value=proc_bad):
            code, body = server.latest_compat_response(ROOT, {'action': 'status'})
        self.assertEqual(code, 502)
        self.assertFalse(body['ok'])

    def test_run_manager_unroots_even_when_root_poll_times_out(self):
        calls = []

        def fake_set_root(enabled):
            calls.append(('root', enabled))
            if enabled:
                raise safety.SafetyError('adbd did not switch to uid=0 within 40s')
            return 'uid=2000(shell)'

        with patch.object(safety, 'set_adb_root', side_effect=fake_set_root), \
             patch.object(safety, 'shell_identity', return_value='uid=2000(shell)'), \
             patch.object(safety, 'run', side_effect=AssertionError('manager must not run')):
            ok, report = startup_compat._run_manager('apply', 'unit-test-timeout', startup_compat.SHIM_SHA)
        self.assertFalse(ok)
        self.assertEqual(calls, [('root', True), ('root', False)])
        self.assertTrue(report['root_attempted'])

    def test_run_manager_fails_closed_if_unroot_fails(self):
        calls = []

        def fake_set_root(enabled):
            calls.append(('root', enabled))
            if enabled:
                return 'uid=0(root)'
            raise safety.SafetyError('unroot failed')

        with patch.object(safety, 'set_adb_root', side_effect=fake_set_root), \
             patch.object(safety, 'run', return_value='{}'):
            ok, report = startup_compat._run_manager('rollback', 'unit-test-unroot-fail')
        self.assertFalse(ok)
        self.assertIn('cleanup_error', report)
        self.assertEqual(calls, [('root', True), ('root', False)])

    def test_ensure_adb_server_never_touches_running_server_and_starts_when_closed(self):
        class DummyConn:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch.object(safety.socket, 'create_connection', return_value=DummyConn()), \
             patch.object(safety, 'run', side_effect=AssertionError('must not start-server')):
            self.assertFalse(safety.ensure_adb_server())

        run_calls = []
        with patch.object(safety.socket, 'create_connection', side_effect=ConnectionRefusedError()), \
             patch.object(safety, 'mumu_home', return_value=Path('F:/MuMu')), \
             patch.object(safety, 'adb_candidates', return_value=[Path('F:/Nox/bin/nox_adb.exe')]), \
             patch.object(safety, '_read_adb_client', return_value={'protocol': 36, 'version': '1.0.36'}), \
             patch.object(safety, 'run', side_effect=lambda *a, **kw: run_calls.append(a) or ''), \
             patch.object(safety, 'adb_server_version', return_value=36):
            self.assertTrue(safety.ensure_adb_server())
        self.assertEqual(len(run_calls), 1)
        self.assertEqual(run_calls[0][1:], ('-P', '5037', 'start-server'))


if __name__ == '__main__':
    unittest.main()

"""Scores-view workflow tests: page classification, navigation and server routing."""
from pathlib import Path
import json
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.request
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'desktop'))
sys.path.insert(0, str(ROOT / 'mumu'))
import core  # noqa: E402
import automation  # noqa: E402
import startup  # noqa: E402
import startup_compat12  # noqa: E402
from profiles import Profiles  # noqa: E402
from server import make_server  # noqa: E402

PACKAGE = 'net.crigh.hzkjsport'
HOME = f'''<hierarchy rotation="0"><node package="{PACKAGE}" class="android.widget.FrameLayout" clickable="true" enabled="true" bounds="[100,700][300,760]"><node package="{PACKAGE}" class="android.widget.TextView" resource-id="{PACKAGE}:id/tv_home_model_title" text="开始锻炼" clickable="false" enabled="true" visible-to-user="true" bounds="[131,712][223,744]"/></node></hierarchy>'''
EXERCISE = f'''<hierarchy rotation="0"><node package="{PACKAGE}" class="android.widget.FrameLayout" clickable="true" enabled="true" bounds="[200,1000][400,1100]"><node package="{PACKAGE}" class="android.widget.TextView" resource-id="{PACKAGE}:id/tv_sport_total_tips" text="本学期锻炼数据统计" clickable="false" enabled="true" visible-to-user="true" bounds="[60,257][396,306]"/><node package="{PACKAGE}" class="android.widget.TextView" text="锻炼记录" clickable="false" enabled="true" visible-to-user="true" bounds="[211,1015][355,1064]"/></node><node package="{PACKAGE}" class="android.widget.Button" resource-id="{PACKAGE}:id/btn_start" text="开始课外锻炼" clickable="true" enabled="true" visible-to-user="true" bounds="[108,1507][792,1600]"/></hierarchy>'''
RECORDS = f'''<hierarchy rotation="0"><node package="{PACKAGE}" class="android.widget.TextView" resource-id="{PACKAGE}:id/tv_term" text="46" clickable="false" enabled="true" visible-to-user="true" bounds="[103,934][179,1022]"/></hierarchy>'''


def make_draft():
    return {'points': [[30.5126406, 114.413853], [30.51243, 114.41341], [30.512197, 114.413275]],
            'values': {'km': '2.1', 'pace': '4:10', 'deviation': '0', 'ramp': '0', 'loop': 'true',
                       'direction': '0', 'instance': '15', 'mumu_home': 'F:/MuMu',
                       'sports_version': '1.2.1', 'preset': ''},
            'flags': {'random_start': True, 'orientation': False, 'automatic': True, 'fast': True}}


class FakeUI:
    def __init__(self):
        self.pages = [HOME, EXERCISE, EXERCISE, RECORDS]
        self.taps = []
        self.launched = 0
        self.closed = False

    def launch(self):
        self.launched += 1

    def snapshot(self):
        return self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]

    def tap(self, position):
        self.taps.append(position)

    def back(self):
        raise AssertionError('navigation should not need Back on the known pages')

    def close(self):
        self.closed = True


class ScoresViewTests(unittest.TestCase):
    def test_page_classifier_distinguishes_records_and_workout_screens(self):
        self.assertEqual(core.ScoresWorkflow.page_kind(HOME), 'home')
        self.assertEqual(core.ScoresWorkflow.page_kind(EXERCISE), 'exercise')
        self.assertEqual(core.ScoresWorkflow.page_kind(RECORDS), 'records')
        workout = HOME.replace('tv_home_model_title', 'btn_finish')
        self.assertEqual(core.ScoresWorkflow.page_kind(workout), 'workout')

    def test_view_flow_loads_compat_only_and_taps_records_never_start(self):
        with tempfile.TemporaryDirectory() as folder:
            data_dir = Path(folder) / 'profiles' / 'one'
            wf = core.ScoresWorkflow(ROOT, data_dir)
            wf.state = {'job': 'a' * 32, 'phase': 'view_pending', 'message': '准备', 'steps': {},
                        'config': {'instance': '15', 'sports_version': '1.2.1', 'mumu_home': ''}}
            wf.busy = True
            clock = [1000.0]
            ui = FakeUI()
            compat_calls = []
            device = {'index': 15, 'name': 'mumu12', 'android_version': '12.0', 'is_process_started': True,
                      'is_android_started': True, 'adb_host_ip': '127.0.0.1', 'adb_port': 16864,
                      'created_timestamp': 12345}
            def fake_cli(*args, **kwargs):
                if args[:3] == ('main', 'engine', 'state'):
                    return {'return': {'12': {'installed': True}}}
                if args[:1] == ('info',):
                    return device
                raise AssertionError('unexpected cli call: ' + repr(args))
            def fake_prepare(index, created, read_instance, adb, check, progress):
                compat_calls.append((index, created))
                return {'changed': False, 'bridge_sha256': 'x', 'boot': 'b'}
            def fake_wait(seconds):
                clock[0] += max(seconds, 5)
                wf.check()
            wf.discover = lambda supplied='': 'F:/MuMu'
            wf.ensure_manager = lambda: None
            wf.cli = fake_cli
            wf.devices = lambda: [device]
            wf.reserve_instance = lambda: None
            wf.release_instance = lambda: None
            wf.adb = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout='', stderr='')
            wf.package = lambda name: True
            wf.ps = lambda *a, **k: (_ for _ in ()).throw(AssertionError('unexpected APK install'))
            wf.wait_user_unlocked = lambda **kwargs: None
            wf.wait = fake_wait
            wf.start_automatic_bridges = lambda *a, **k: (_ for _ in ()).throw(AssertionError('bridges must not start'))
            wf.ensure_location_ready = lambda *a, **k: (_ for _ in ()).throw(AssertionError('location setup must not run'))
            fake_ui_class = lambda *a, **k: ui
            with patch.object(core, 'require_desktop_context', lambda: None), \
                 patch.object(core, 'time', types.SimpleNamespace(monotonic=lambda: clock[0])), \
                 patch.object(core, 'sports_installation_matches', lambda *a: True), \
                 patch.object(core, 'run', lambda *a, **k: types.SimpleNamespace(returncode=0, stdout='', stderr='')), \
                 patch.object(startup_compat12, 'prepare_startup', side_effect=fake_prepare), \
                 patch.object(startup, 'wait_readable_startup', lambda *a, **k: HOME), \
                 patch.object(automation, 'AdbUI', fake_ui_class):
                wf.execute_view()
            self.assertEqual(wf.state['phase'], 'complete', wf.state)
            self.assertFalse(wf.busy)
            self.assertEqual(compat_calls, [('15', 12345)])
            self.assertEqual(ui.launched, 1)
            self.assertEqual(ui.taps, [(200, 730), (300, 1050)])
            self.assertNotIn((450, 1553), ui.taps)
            self.assertTrue(ui.closed)
            self.assertEqual(wf.state['steps']['view_compat']['status'], 'done')
            self.assertEqual(wf.state['steps']['view_app']['status'], 'done')
            self.assertIn('未开始运动', wf.state['message'])

    def test_scores_endpoint_validates_profile_and_passes_instance(self):
        with tempfile.TemporaryDirectory() as folder:
            server = make_server(ROOT, Path(folder))
            server.profiles.save_settings('one', make_draft())
            view = server.profiles.view('one')
            called = {}
            def fake_start(instance, version, home=''):
                called.update(instance=instance, version=version, home=home)
                view.state.update(phase='view_pending', message='已开始')
                return view.snapshot()
            view.start_view = fake_start
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 3)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            base = 'http://127.0.0.1:' + str(server.server_port)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def request(path, payload=None):
                data = None if payload is None else json.dumps(payload).encode()
                req = urllib.request.Request(base + path, data=data, headers={'Authorization': 'Bearer ' + server.token,
                                                                              'Content-Type': 'application/json'})
                with opener.open(req) as response:
                    return json.load(response)
            gate = request('/api/gate')
            self.assertEqual(gate['profiles'], ['one'])
            self.assertNotIn('default', gate['profiles'])
            result = request('/api/scores/start?profile=one', {'instance': '15', 'sports_version': '1.2.1'})
            self.assertEqual(result['message'], '已开始')
            self.assertEqual(called, {'instance': '15', 'version': '1.2.1', 'home': 'F:/MuMu'})
            with self.assertRaises(urllib.error.HTTPError) as missing:
                request('/api/scores/start', {'instance': '15', 'sports_version': '1.2.1'})
            self.assertEqual(missing.exception.code, 400)


if __name__ == '__main__':
    unittest.main()

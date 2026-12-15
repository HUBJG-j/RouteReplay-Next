from pathlib import Path
import json,math,re,sys,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'desktop'),str(ROOT/'mumu')]
from sports_probe import probe, check_restart_safe, summarize_native_failure
from automation import PACKAGE
from vm_process import verified_log_pid
import tempfile


class FakeUI:
    def __init__(self):self.commands=[];self.launched=0
    def pid(self):return '123'
    def launch(self):self.launched+=1
    def snapshot(self):return '<hierarchy><node package="'+PACKAGE+'" text="用户协议" enabled="true" clickable="true"/></hierarchy>'
    def command(self,*args,**kwargs):
        self.commands.append(args)
        if args[:3]==('shell','dumpsys','package'):return 'versionName=1.2.1'
        if args[0]=='logcat':return 'FORTIFY: pthread_mutex_lock called on a destroyed mutex libstub000.so'
        return '9'


class Iteration085Tests(unittest.TestCase):
    def test_default_is_west_with_exactly_three_distinct_tracks(self):
        presets=json.loads((ROOT/'examples/hust-presets.json').read_text('utf8'))
        self.assertEqual([p['id'] for p in presets],['west','main','east'])
        self.assertEqual(presets[0]['name'],'西操场')
        for preset in presets:
            points=preset['points']
            self.assertGreater(len(points),50)
            self.assertTrue(all(30.50<p[0]<30.53 and 114.39<p[1]<114.44 for p in points))
            total=0
            for a,b in zip(points,points[1:]+points[:1]):
                distance=math.hypot((a[0]-b[0])*111195,(a[1]-b[1])*111195*math.cos(math.radians(a[0])))
                self.assertLess(distance,6)
                total+=distance
            self.assertTrue(390<total<415,(preset['name'],total))
        east=presets[2]
        self.assertEqual(east['source']['inner_way'],1023821177)
        self.assertTrue(399<sum(math.hypot((a[0]-b[0])*111195,(a[1]-b[1])*111195*math.cos(math.radians(a[0]))) for a,b in zip(east['points'],east['points'][1:]+east['points'][:1]))<402)

    def test_android_and_desktop_geometry_agree(self):
        presets=json.loads((ROOT/'examples/hust-presets.json').read_text('utf8'))
        java=(ROOT/'src/lab/route/replay/TrackPresets.java').read_text('utf8')
        points=[tuple(map(float,p)) for p in re.findall(r'\{(\d+\.\d+), (\d+\.\d+)\}',java)]
        self.assertEqual(points,[tuple(p) for track in presets for p in track['points']])
        self.assertIn('DEFAULT = 0',java)

    def test_repeated_probe_does_not_inject_click_install_or_clear(self):
        ui=FakeUI()
        with patch('sports_probe.wait_readable_startup',return_value=ui.snapshot()):
            report=probe(ui,cycles=3,relaunch=True,progress=lambda _:None,sleep=lambda _:None)
        self.assertTrue(report['repeated_startup_passed'])
        self.assertEqual(ui.launched,3)
        self.assertEqual(sum('force-stop' in c for c in ui.commands),3)
        for command in ui.commands:
            self.assertFalse(set(command)&{'install','uninstall','clear','root','su','input'})

    def test_one_start_cannot_be_claimed_as_repeated_success(self):
        ui=FakeUI()
        with patch('sports_probe.wait_readable_startup',return_value=ui.snapshot()):
            report=probe(ui,progress=lambda _:None,sleep=lambda _:None)
        self.assertTrue(report['requested_cycles_passed'])
        self.assertFalse(report['repeated_startup_passed'])

    def test_probe_refuses_to_close_active_workout(self):
        ui=FakeUI()
        ui.snapshot=lambda:'<hierarchy><node package="'+PACKAGE+'" resource-id="'+PACKAGE+':id/btn_finish" enabled="true" clickable="true" bounds="[0,0][10,10]"/></hierarchy>'
        with self.assertRaisesRegex(RuntimeError,'未结束'):check_restart_safe(ui)
        self.assertEqual(ui.commands,[])

    def test_native_signature_does_not_assert_root_cause(self):
        signals=summarize_native_failure('libstub000.so pthread_mutex_lock called on a destroyed mutex Process exited cleanly (0)')
        self.assertEqual(signals['destroyed_mutex'],1)
        self.assertTrue(signals['shell_library_mentioned'])
        self.assertTrue(signals['self_exit_zero'])
        self.assertNotIn('root_cause',signals)

    def test_vm_log_fallback_checks_uuid_executable_and_process_lifetime(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)/'vms/MuMuPlayer-12.0-6'
            (folder/'logs').mkdir(parents=True)
            executable=str((Path(directory)/'MuMuVMMHeadless.exe').resolve())
            (folder/'logs/VBox.log').write_text('Log opened 2026-12-04T17:04:18.647693900Z\nExecutable: '+executable+'\nProcess ID: 5968\nVmUuid <string> = "11111111-1111-1111-1111-111111111111"\n',encoding='utf8')
            config=folder/'MuMuPlayer-12.0-6.nemu'
            config.write_text('<VirtualBox><Machine uuid="{11111111-1111-1111-1111-111111111111}"/></VirtualBox>')
            current={'pid':5968,'path':executable,'started':'2026-12-04T17:04:18.575467+00:00'}
            self.assertEqual(verified_log_pid(directory,'MuMuPlayer-12.0-6',lambda *a,**k:json.dumps(current)),5968)
            current['started']='2026-12-04T18:00:00+00:00'
            with self.assertRaisesRegex(RuntimeError,'Stale'):verified_log_pid(directory,'MuMuPlayer-12.0-6',lambda *a,**k:json.dumps(current))
            current['started']='2026-12-04T17:04:18.575467+00:00'
            config.write_text('<VirtualBox><Machine uuid="{22222222-2222-2222-2222-222222222222}"/></VirtualBox>')
            with self.assertRaisesRegex(RuntimeError,'UUID'):verified_log_pid(directory,'MuMuPlayer-12.0-6',lambda *a,**k:json.dumps(current))


if __name__=='__main__':unittest.main()

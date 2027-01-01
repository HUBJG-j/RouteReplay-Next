from pathlib import Path
import base64, sys, unittest
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'desktop'))
from core import Workflow, HELPER_ATTEMPTS

def stub_workflow():
    wf=Workflow.__new__(Workflow)
    wf.state={'start_command_sent':False,'bridges_started':['helper']}
    wf.events=[]
    wf.tracker=SimpleNamespace(event=lambda *args,**kwargs: wf.events.append((args,kwargs)))
    wf.save=lambda: None; wf.step=lambda *args: None; wf.wait=lambda seconds: None
    return wf

class HelperRecoveryTests(unittest.TestCase):
    def test_observed_target_death_errors_are_retryable(self):
        samples=[
            'helper 启动失败：... ERROR:COMPAT_TARGET_TERMINATED: the target process was terminated with signal 9 during attach.',
            'helper 启动失败：ERROR:COMPAT_ATTACH_FAILED pid=4651: unable to write to process memory: No such process',
            'COMPAT_ALREADY_ATTEMPTED: this process already had a helper connection attempt.',
            'COMPAT_TARGET_CHANGED: target process lifetime was not stable',
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertTrue(Workflow.helper_failure_retryable(sample))

    def test_configuration_errors_are_not_retryable(self):
        samples=[
            'Android 12 startup adapter is missing',
            'The GPS helper is already running',
            'The matching Android diagnostic server and Python runtime 16 are required',
            'COMPAT_SERVER_NOT_READY',
            'relay 启动失败：MuMu relay stopped with an error.',
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertFalse(Workflow.helper_failure_retryable(sample))

    def test_killed_target_classification(self):
        self.assertTrue(Workflow.helper_failure_killed_target('COMPAT_TARGET_TERMINATED signal 9'))
        self.assertTrue(Workflow.helper_failure_killed_target('COMPAT_ATTACH_FAILED pid=1 No such process'))
        self.assertFalse(Workflow.helper_failure_killed_target('COMPAT_ALREADY_ATTEMPTED'))

    def test_attempt_budget_is_bounded(self):
        self.assertEqual(HELPER_ATTEMPTS,4)

    def test_automatic_bridges_retry_on_fresh_process_and_succeed(self):
        wf=stub_workflow()
        boots=iter(['boot-a','boot-a']); wf.guest_boot_id=lambda: next(boots)
        calls=[]; attempts=[]
        def fake_start_bridge(name,script):
            attempts.append(name)
            if name=='relay': return
            if attempts.count('helper')==1: raise RuntimeError('helper 启动失败：ERROR:COMPAT_ATTACH_FAILED pid=1: unable to write to process memory: No such process')
        wf.start_bridge=fake_start_bridge
        wf.reopen_sports_home=lambda: calls.append('reopen')
        wf.start_automatic_bridges({'sports_version':'1.2.1','automatic':True},attempts=4)
        self.assertEqual(attempts,['relay','helper','helper'])
        self.assertEqual(calls,['reopen'])

    def test_automatic_bridges_refuse_retry_after_guest_reboot(self):
        wf=stub_workflow()
        boots=iter(['boot-a','boot-b']); wf.guest_boot_id=lambda: next(boots)
        def fake_start_bridge(name,script):
            if name=='relay': return
            raise RuntimeError('ERROR:COMPAT_TARGET_CHANGED')
        wf.start_bridge=fake_start_bridge
        calls=[]; wf.reopen_sports_home=lambda: calls.append('reopen')
        with self.assertRaisesRegex(RuntimeError,'重启'):
            wf.start_automatic_bridges({'sports_version':'1.2.1','automatic':True},attempts=4)
        self.assertEqual(calls,[])

    def test_repeated_attach_kills_cold_restart_once_then_succeed(self):
        wf=stub_workflow()
        wf.guest_boot_id=lambda: 'boot-a'
        calls=[]; attempts=[]
        def fake_start_bridge(name,script):
            attempts.append(name)
            if name=='relay': return
            if attempts.count('helper')<=2: raise RuntimeError('ERROR:COMPAT_ATTACH_FAILED pid=1: unable to write to process memory: No such process')
        wf.start_bridge=fake_start_bridge
        wf.reopen_sports_home=lambda: calls.append('reopen')
        wf.cold_restart_instance=lambda config: calls.append('cold')
        wf.start_automatic_bridges({'sports_version':'1.2.1','automatic':True},attempts=4)
        self.assertEqual(attempts,['relay','helper','helper','relay','helper'])
        self.assertEqual(calls,['reopen','cold'])

class StatusQueryTests(unittest.TestCase):
    def test_remote_retries_transient_error_then_succeeds(self):
        wf=Workflow.__new__(Workflow); wf.state={}; wf.index='15'; wf.events=[]
        wf.tracker=SimpleNamespace(event=lambda *args,**kwargs: wf.events.append((args,kwargs)))
        wf.save=lambda: None; wf.check=lambda: None
        payload=base64.b64encode(b'{"state":"running"}').decode('ascii')
        calls=[]
        def fake_adb(*args,**kwargs):
            calls.append(args)
            if len(calls)==1: raise RuntimeError('ADB 端口被占用或服务尚未就绪')
            return SimpleNamespace(stdout='Broadcast completed: result=0, data="'+payload+'"')
        wf.adb=fake_adb
        with patch('core.time.sleep',lambda s:None):
            result=wf.remote()
        self.assertEqual(result['state'],'running')
        self.assertEqual(len(calls),2)
        self.assertTrue(wf.control_available)
        self.assertTrue(any('status_query_error' in str(e) for e in wf.events))

    def test_remote_preserves_instance_after_retries_exhausted(self):
        wf=Workflow.__new__(Workflow); wf.state={}; wf.index='15'; wf.events=[]
        wf.tracker=SimpleNamespace(event=lambda *args,**kwargs: wf.events.append((args,kwargs)))
        wf.save=lambda: None; wf.check=lambda: None
        wf.adb=lambda *args,**kwargs: (_ for _ in ()).throw(RuntimeError('ADB 端口被占用或服务尚未就绪'))
        with patch('core.time.sleep',lambda s:None), self.assertRaisesRegex(RuntimeError,'ADB 或任务状态接口无响应'):
            wf.remote()
        self.assertTrue(wf.state.get('preserve_instance'))
        self.assertTrue(wf.state.get('remote_status_unknown'))


class MuMuCompatibilityTests(unittest.TestCase):
    def test_renderer_6823_and_6825_are_allowlisted(self):
        import json
        manifest=json.loads((ROOT/'mumu'/'renderer-builds.json').read_text(encoding='utf-8'))
        entry=manifest['builds']['d472cd6b4315a5d744676dff2b45f8448775ecc3841953c1d12b843fc8744946']
        self.assertIn('6.8.23.0', entry['version'])
        self.assertIn('6.8.25.0', entry['version'])
        self.assertIn('6.8.23.0', entry['host_versions_verified'])
        self.assertIn('6.8.25.0', entry['host_versions_verified'])

if __name__=='__main__':unittest.main()

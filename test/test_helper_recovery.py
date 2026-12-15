from pathlib import Path
import sys,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'desktop'))
from core import Workflow, HELPER_ATTEMPTS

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

    def test_attempt_budget_is_bounded(self):
        self.assertEqual(HELPER_ATTEMPTS,4)

    def test_start_helper_bridge_retries_on_fresh_process_and_succeeds(self):
        from types import SimpleNamespace
        wf=Workflow.__new__(Workflow)
        wf.state={'start_command_sent':False,'bridges_started':['helper']}
        wf.tracker=SimpleNamespace(event=lambda *args,**kwargs: None)
        wf.save=lambda: None; wf.step=lambda *args: None; wf.wait=lambda seconds: None
        boots=iter(['boot-a','boot-a']); wf.guest_boot_id=lambda: next(boots)
        calls=[]; attempts=[]
        def fake_start_bridge(name,script):
            attempts.append(name)
            if len(attempts)==1: raise RuntimeError('helper 启动失败：ERROR:COMPAT_ATTACH_FAILED pid=1: unable to write to process memory: No such process')
        wf.start_bridge=fake_start_bridge
        wf.reopen_sports_home=lambda: calls.append('reopen')
        wf.start_helper_bridge(attempts=4)
        self.assertEqual(attempts,['helper','helper'])
        self.assertEqual(calls,['reopen'])

    def test_start_helper_bridge_refuses_retry_after_guest_reboot(self):
        from types import SimpleNamespace
        wf=Workflow.__new__(Workflow)
        wf.state={'start_command_sent':False,'bridges_started':['helper']}
        wf.tracker=SimpleNamespace(event=lambda *args,**kwargs: None)
        wf.save=lambda: None; wf.step=lambda *args: None; wf.wait=lambda seconds: None
        boots=iter(['boot-a','boot-b']); wf.guest_boot_id=lambda: next(boots)
        def fake_start_bridge(name,script): raise RuntimeError('ERROR:COMPAT_TARGET_CHANGED')
        wf.start_bridge=fake_start_bridge
        calls=[]; wf.reopen_sports_home=lambda: calls.append('reopen')
        with self.assertRaisesRegex(RuntimeError,'重启'):
            wf.start_helper_bridge(attempts=4)
        self.assertEqual(calls,[])

if __name__=='__main__':unittest.main()

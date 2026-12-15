from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'mumu'))
from compat_transport import wait_for_server, process_identity, wait_for_target


class TransportTests(unittest.TestCase):
    def test_process_identity_handles_parentheses_and_pid_reuse(self):
        stat='4194 (app (worker)) '+' '.join(['S']+['0']*18+['12345'])
        self.assertEqual(process_identity('boot-id\n'+stat,4194),'boot-id|4194|12345')
        with self.assertRaises(RuntimeError):process_identity('boot-id\n'+stat,4195)

    def test_target_restart_prevents_attach_even_with_same_pid(self):
        tick=[0];calls=[]
        def read():
            calls.append(tick[0]);return 'boot|4194|1' if tick[0]<1 else 'boot|4194|2'
        def sleep(seconds):tick[0]+=seconds
        with self.assertRaisesRegex(RuntimeError,'changed'):
            wait_for_target(read,'boot|4194|1',clock=lambda:tick[0],sleep=sleep)
        self.assertEqual(tick[0],1)

    def test_stable_process_is_observed_for_the_full_interval(self):
        tick=[0];samples=[]
        def sleep(seconds):tick[0]+=seconds
        wait_for_target(lambda:samples.append(tick[0]) or 'identity','identity',clock=lambda:tick[0],sleep=sleep)
        self.assertEqual(samples[0],0)
        self.assertEqual(samples[-1],3)

    def test_connection_check_never_queries_android_processes_or_attaches(self):
        class NotReady(Exception):pass
        class Device:
            calls=0
            def enumerate_processes(self):raise AssertionError('Android process query must not be used as a ping')
            def attach(self,*args):raise AssertionError('Handshake must not attach')
            def enumerate_pending_spawn(self):
                self.calls+=1
                if self.calls==1:raise NotReady()
                return []
        device=Device()
        wait_for_server(device,(NotReady,),sleep=lambda _:None)
        self.assertEqual(device.calls,2)

    def test_unexpected_android_failure_is_not_retried(self):
        class Device:
            calls=0
            def enumerate_pending_spawn(self):
                self.calls+=1;raise RuntimeError('DeadSystemException')
        device=Device()
        with self.assertRaisesRegex(RuntimeError,'DeadSystem'):wait_for_server(device,(ConnectionError,))
        self.assertEqual(device.calls,1)

    def test_unreachable_server_has_a_deadline(self):
        tick=[0]
        class Device:
            def enumerate_pending_spawn(self):raise ConnectionError('offline')
        def sleep(seconds):tick[0]+=seconds
        with self.assertRaises(ConnectionError):wait_for_server(Device(),(ConnectionError,),timeout=1,clock=lambda:tick[0],sleep=sleep)
        self.assertLessEqual(tick[0],1.25)

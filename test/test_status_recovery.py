"""Status reads must never turn an unresponsive VM into an idle task."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
from core import Workflow


class StatusRecoveryTests(unittest.TestCase):
    def workflow(self, folder):
        w=Workflow(Path(folder),folder)
        w.index='15';w.home='F:/MuMu';w.serial='127.0.0.1:16864'
        return w

    def result(self,state='running'):
        data=base64.b64encode(json.dumps({'job':'a'*32,'state':state}).encode()).decode()
        return subprocess.CompletedProcess([],0,'Broadcast completed: result=0, data="'+data+'"','')

    def test_busy_receiver_retries_read_only_after_shell_probe(self):
        with tempfile.TemporaryDirectory() as folder:
            w=self.workflow(folder)
            w.adb=Mock(side_effect=[subprocess.TimeoutExpired('status',10),
                subprocess.CompletedProcess([],0,'ROUTE_STATUS_LINK_OK\n',''),self.result()])
            self.assertEqual(w.remote()['state'],'running')
            self.assertEqual(len(w.adb.call_args_list),3)
            self.assertEqual(w.adb.call_args_list[-1].kwargs['timeout'],15)
            self.assertEqual(w.adb.call_args_list[0].args[:5],('shell','am','broadcast','-f','0x10000020'))
            self.assertEqual(w.adb.call_args_list[-1].args[:5],('shell','am','broadcast','-f','0x10000020'))
            self.assertTrue(w.control_available)

    def test_frozen_shell_preserves_vm_after_bounded_status_retries(self):
        with tempfile.TemporaryDirectory() as folder:
            w=self.workflow(folder);w.control_available=True
            w.adb=Mock(side_effect=[subprocess.TimeoutExpired('status',10),subprocess.TimeoutExpired('echo',3)]*3)
            with patch('core.time.sleep',lambda s:None), self.assertRaisesRegex(RuntimeError,'无法确认'):
                w.remote()
            self.assertEqual(w.adb.call_count,6)
            self.assertFalse(w.control_available)
            w.cli=Mock(side_effect=AssertionError('Must not shut down unknown task'))
            with self.assertRaisesRegex(RuntimeError,'任务状态无法确认'):w.exit_mumu()
            w.stop_remote()
            self.assertEqual(w.adb.call_count,6)
            saved=json.loads((Path(folder)/'workflow.json').read_text('utf8'))
            self.assertTrue(saved['remote_status_unknown'])

    def test_missing_and_unrecognised_status_are_not_idle(self):
        for response in [subprocess.CompletedProcess([],0,'Broadcast completed: result=0',''),self.result('unknown')]:
            with self.subTest(response=response.stdout),tempfile.TemporaryDirectory() as folder:
                w=self.workflow(folder);w.adb=Mock(return_value=response)
                with self.assertRaisesRegex(RuntimeError,'无法确认'):w.remote()
                self.assertTrue(w.state['preserve_instance'])

if __name__=='__main__':unittest.main()

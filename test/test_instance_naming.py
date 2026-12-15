from pathlib import Path
import sys,tempfile,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'desktop'))
from core import Workflow,DEFAULT_INSTANCE_NAME

class NewInstanceNamingTests(unittest.TestCase):
    def test_new_instance_is_renamed_to_replay_instance(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder)
            calls=[];steps=[]
            def fake_devices():
                if any(call[0]=='create' for call in calls):
                    return [{'index':'15','android_version':'12.0'},{'index':'16','android_version':'12.0'},{'index':'17','android_version':'12.0'}]
                return [{'index':'15','android_version':'12.0'},{'index':'16','android_version':'12.0'}]
            def fake_cli(*args,timeout=30):
                calls.append(args);return {}
            workflow.devices=fake_devices;workflow.cli=fake_cli;workflow.step=lambda *args:steps.append(args)
            workflow.create_instance()
            self.assertEqual(DEFAULT_INSTANCE_NAME,'回放实例')
            self.assertEqual(workflow.index,'17')
            self.assertIn(('create','--number','1','--version','12','--mini'),calls)
            self.assertIn(('rename','--vmindex','17','--name','回放实例'),calls)

if __name__=='__main__':unittest.main()

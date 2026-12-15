from pathlib import Path
import sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'desktop'))
from core import Workflow

class NewInstanceNamingTests(unittest.TestCase):
    def test_new_instance_is_named_after_route_replay_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            profile_dir=Path(folder)/'profiles'/'profile_a'
            workflow=Workflow(ROOT,profile_dir)
            calls=[];steps=[]
            def fake_devices():
                if any(call[0]=='create' for call in calls):
                    return [{'index':'15','android_version':'12.0'},{'index':'16','android_version':'12.0'},{'index':'17','android_version':'12.0'}]
                return [{'index':'15','android_version':'12.0'},{'index':'16','android_version':'12.0'}]
            def fake_cli(*args,timeout=30):
                calls.append(args);return {}
            workflow.devices=fake_devices;workflow.cli=fake_cli;workflow.step=lambda *args:steps.append(args)
            workflow.create_instance()
            self.assertEqual(workflow.profile,'profile_a')
            self.assertEqual(workflow.index,'17')
            self.assertIn(('create','--number','1','--version','12','--mini'),calls)
            self.assertIn(('rename','--vmindex','17','--name','profile_a'),calls)

    def test_default_profile_uses_default_name(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,Path(folder))
            calls=[]
            workflow.devices=lambda: [{'index':'18','android_version':'12.0'}] if not calls else [{'index':'18','android_version':'12.0'},{'index':'19','android_version':'12.0'}]
            workflow.cli=lambda *args,timeout=30: calls.append(args) or {}
            workflow.step=lambda *args: None
            workflow.create_instance()
            self.assertIn(('rename','--vmindex','19','--name','default'),calls)

if __name__=='__main__':unittest.main()

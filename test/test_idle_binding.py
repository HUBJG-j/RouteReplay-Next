from pathlib import Path
import json,sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
from core import Workflow

class IdleBindingTests(unittest.TestCase):
    def read(self,state):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder,'workflow.json').write_text(json.dumps(state),encoding='utf8')
            return Workflow(folder,folder).snapshot()
    def test_idle_empty_job_retains_binding_after_restart(self):
        state={'job':'','phase':'idle','message':'ready','steps':{},'config':None,'resolved_instance':'9','resolved_home':'F:/MuMu','resolved_created':12345}
        for _ in range(2):
            read=self.read(state)
            self.assertEqual(read['resolved_instance'],'9')
            self.assertEqual(read['resolved_home'],'F:/MuMu')
            self.assertEqual(read['resolved_created'],12345)
            self.assertEqual(read['phase'],'idle');self.assertFalse(read['busy']);self.assertIsNone(read['config'])
            state={k:v for k,v in read.items() if k!='busy'}
    def test_empty_job_cannot_restore_unfinished_task(self):
        read=self.read({'job':'','phase':'running','config':None,'resolved_instance':'9'})
        self.assertEqual(read['phase'],'idle');self.assertNotIn('resolved_instance',read)
    def test_valid_unfinished_job_still_becomes_paused(self):
        read=self.read({'job':'a'*32,'phase':'checking','config':None,'resolved_instance':'9'})
        self.assertEqual(read['phase'],'paused');self.assertEqual(read['resolved_instance'],'9')

if __name__=='__main__':unittest.main()

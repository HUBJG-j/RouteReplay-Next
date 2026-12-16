from pathlib import Path
import importlib.util, subprocess, sys, types, unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'desktop'))
sys.path.insert(0,str(ROOT/'mumu'))
def load_relay():
    spec=importlib.util.spec_from_file_location('relay_fix_test',ROOT/'mumu/relay.py')
    module=importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules,{'frida':types.SimpleNamespace()}): spec.loader.exec_module(module)
    return module

class RelayLocationTests(unittest.TestCase):
    def test_send_position_retries_transient_timeout(self):
        relay=load_relay(); calls=[]
        def fake_invoke(*args,**kwargs):
            calls.append(args)
            if len(calls)==1: raise subprocess.TimeoutExpired(args,3)
            return '{"errcode":0}'
        relay.invoke=fake_invoke
        relay.send_position('cli',16,30.5,114.4)
        self.assertEqual(len(calls),2)

    def test_send_position_reports_failure_after_retries(self):
        relay=load_relay(); calls=[]
        def fake_invoke(*args,**kwargs):
            calls.append(args); raise subprocess.TimeoutExpired(args,3)
        relay.invoke=fake_invoke
        with self.assertRaisesRegex(RuntimeError,'location command failed'):
            relay.send_position('cli',16,30.5,114.4)
        self.assertEqual(len(calls),2)

class HomeErrorPageTests(unittest.TestCase):
    RETRY='<hierarchy><node package="net.crigh.hzkjsport" text="数据获取失败(ㄒoㄒ)~~" resource-id="net.crigh.hzkjsport:id/error_retry_view" clickable="true" enabled="true" visible-to-user="true" bounds="[330,702][570,942]"/></hierarchy>'
    HOME='<hierarchy><node package="net.crigh.hzkjsport" text="开始锻炼" clickable="true" enabled="true" visible-to-user="true" bounds="[0,0][100,50]"/></hierarchy>'
    def workflow(self):
        import core
        wf=core.Workflow.__new__(core.Workflow)
        wf.state={}; wf.saved=0; wf.steps=[]
        wf.save=lambda: None; wf.check=lambda: None; wf.wait=lambda seconds: None
        wf.step=lambda *args: wf.steps.append(args)
        return wf
    def ui(self,snapshots):
        class UI:
            def __init__(self): self.snapshots=list(snapshots); self.taps=[]; self.views=0
            def snapshot(self):
                self.views+=1
                return self.snapshots[min(self.views-1,len(self.snapshots)-1)]
            def tap(self,position): self.taps.append(position)
        return UI()
    def test_error_page_clicks_retry_then_accepts_home(self):
        wf=self.workflow(); ui=self.ui([self.RETRY,self.HOME])
        wf.wait_for_sports_home(ui,step_name='bridges')
        self.assertEqual(ui.taps,[(450,822)])
        self.assertEqual(ui.views,2)
        self.assertTrue(any('自动点击重试' in str(args[2]) for args in wf.steps))
    def test_persistent_error_page_fails_after_three_retries(self):
        wf=self.workflow(); ui=self.ui([self.RETRY])
        with self.assertRaisesRegex(RuntimeError,'数据获取失败'):
            wf.wait_for_sports_home(ui,step_name='bridges',timeout=60)
        self.assertEqual(len(ui.taps),3)

if __name__=='__main__':unittest.main()

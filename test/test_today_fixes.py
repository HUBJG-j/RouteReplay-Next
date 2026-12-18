from pathlib import Path
import importlib.util, socket, subprocess, sys, threading, time, types, unittest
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

class RelayResilienceTests(unittest.TestCase):
    def test_position_worker_retries_timeout_and_delivers(self):
        relay=load_relay(); calls=[]; done=threading.Event()
        def fake_send(cli,index,latitude,longitude,attempts=2,timeout=2.0):
            calls.append((latitude,longitude,attempts,timeout))
            if len(calls)==1: raise subprocess.TimeoutExpired('mumu-cli',timeout)
            done.set()
        with patch.object(relay,'send_position',fake_send):
            worker=relay.PositionUpdater('cli',15)
            worker.submit(30.5,114.4)
            self.assertTrue(done.wait(2.0))
            worker.close()
        self.assertGreaterEqual(len(calls),2)
        self.assertEqual(calls[-1][:2],(30.5,114.4))
        self.assertEqual(calls[0][2],1)

    def test_runtime_ack_precedes_emission_wait_and_tolerates_brief_gap(self):
        relay=load_relay(); r=relay.GpsRelay.__new__(relay.GpsRelay)
        r.sequence=0; r.emitted=0; r.missed=0; r.changed=threading.Event(); r.cli='cli'; r.index=15
        r.script=types.SimpleNamespace(exports_sync=types.SimpleNamespace(set_fix=lambda *a: None), on=lambda *a: None)
        submitted=[]; events=[]
        r.updater=types.SimpleNamespace(submit=lambda lat,lon: submitted.append((lat,lon)))
        r.wait_emitted=lambda timeout: (events.append(('wait',r.sequence)) or False)
        r.forward((30.5,114.4,2.5,90.0), ack=lambda: events.append(('ack',r.sequence)))
        self.assertEqual(events[0],('ack',1))
        self.assertEqual(events[1],('wait',1))
        self.assertEqual(submitted,[(30.5,114.4)])
        for _ in range(6): r.forward((30.5,114.4,2.5,90.0), ack=lambda: None)
        self.assertEqual(r.missed,7)
        with self.assertRaisesRegex(RuntimeError,'consecutive'):
            r.forward((30.5,114.4,2.5,90.0), ack=lambda: None)

class RelayWaitKeepaliveTests(unittest.TestCase):
    def test_slow_setup_keeps_sending_wait_lines(self):
        relay=load_relay()
        class Script:
            def on(self,*args): pass
            exports_sync=types.SimpleNamespace(set_fix=lambda *a: None, clear=lambda: None, begin_orientation=lambda: None)
        class FakeFlow:
            may_have_started=False; finished=False
            def __init__(self,ui,progress,cancelled,ready,**options): self.progress=progress
            def check(self): pass
            def require_compatibility(self): pass
            def preflight(self): self.progress('OPEN_APP'); time.sleep(.25)
            def start(self): self.progress('START_EXERCISE'); time.sleep(.25); self.may_have_started=True
            def finish(self): self.finished=True
        class FakeUI:
            def __init__(self,*args): pass
            def close(self): pass
        r=relay.GpsRelay(Script(),None,2)
        def fake_forward(fix,ack=None):
            if ack: ack()
        r.forward=fake_forward
        server,client=socket.socketpair(); client.settimeout(3)
        errors=[]
        def serve():
            try:
                with server: r.replay(server,Path('absent-baseline-file'))
            except Exception as exc: errors.append(exc)
        with patch.object(relay,'ExerciseFlow',FakeFlow), patch.object(relay,'AdbUI',FakeUI), patch.object(relay,'WAIT_KEEPALIVE_SECONDS',.05):
            worker=threading.Thread(target=serve); worker.start()
            with client, client.makefile('rb') as reader:
                client.sendall(b'ROUTE/3 AUTO 0\n')
                self.assertEqual(reader.readline(),b'OK\n')
                client.sendall(b'PREPARE 30.5 114.4 0 90\n')
                waits=0
                while True:
                    line=reader.readline()
                    if line==b'OK\n': break
                    self.assertTrue(line.startswith(b'WAIT '), line)
                    waits+=1
                self.assertGreaterEqual(waits,3)
                client.sendall(b'FIX 30.5 114.4 2.5 90\n')
                self.assertEqual(reader.readline(),b'OK\n')
                client.sendall(b'END\n')
                self.assertEqual(reader.readline(),b'OK\n')
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertFalse(errors)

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

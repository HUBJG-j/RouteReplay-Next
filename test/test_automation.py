"""Offline UI/protocol regressions. Never executes ADB or contacts an account."""
from pathlib import Path
import importlib.util
import socket
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mumu"))
from automation import AdbUI, ExerciseFlow, FlowError, PACKAGE, find_control, running_page
from fast_ui import UiBridge, snapshot as bridge_snapshot
import automation
import json


def node(text="", resource="", clickable=True, enabled=True, x=10):
    import html
    return ('<node package="'+PACKAGE+'" text="'+html.escape(text, quote=True)+'" resource-id="'
            +(PACKAGE+":id/"+resource if resource else "")+'" clickable="'+str(clickable).lower()
            +'" enabled="'+str(enabled).lower()+'" bounds="['+str(x)+',20]['+str(x+80)+',80]"/>')


def xml(*children):
    return '<hierarchy>'+''.join(children)+'</hierarchy>'


class Clock:
    def __init__(self): self.now = 0
    def __call__(self): return self.now
    def sleep(self, seconds): self.now += seconds


class UI:
    def __init__(self, never_end=False, login=False):
        self.screen = 0
        self.delay = 2
        self.taps = []
        self.never_end = never_end
        self.login = login
        self.dumps = 0
    def pid(self): return "123"
    def launch(self): pass
    def snapshot(self):
        self.dumps += 1
        if self.login: return xml(node("登录"))
        if self.delay:
            self.delay -= 1
            return xml(node("加载中", clickable=False))
        if self.screen < 4:
            return xml(node(["开始锻炼", "开始课外锻炼", "自由运动", "跑步-男生"][self.screen]))
        if self.screen == 4:
            return xml(node("运动中", clickable=False), node(resource="btn_finish"),
                       node("00:00:01", "tv_duration", clickable=False))
        if self.screen == 5: return xml(node("确认结束"))
        if self.never_end: return xml(node("加载中", clickable=False))
        return xml(node(resource="sport_detail_scrollView", clickable=False))
    def tap(self, position):
        self.taps.append((self.screen,position))
        self.screen += 1
        self.delay = 2
    def close(self): pass


class FlowTests(unittest.TestCase):
    def test_corrupt_dump_recovers_without_extra_navigation_clicks(self):
        ui=UI();original=ui.snapshot;count=[0]
        def snapshot():
            count[0]+=1
            return 'cat: missing dump' if count[0]<=2 else original()
        ui.snapshot=snapshot;flow=self.flow(ui);flow.start()
        self.assertTrue(flow.started)
        self.assertEqual([screen for screen,_ in ui.taps],[0,1,2,3])

    def test_permanent_bad_dump_stops_before_clicking(self):
        ui=UI();ui.snapshot=lambda:'cat: missing dump'
        with self.assertRaisesRegex(FlowError,'AUTO_UI_UNAVAILABLE'):self.flow(ui).start()
        self.assertEqual(ui.taps,[])

    def test_unified_identity_login_prompt_is_not_a_ready_home_page(self):
        ui=UI();ui.snapshot=lambda:xml(node('请使用智慧华中大统一身份认证账号登录'))
        with self.assertRaisesRegex(FlowError,'AUTO_LOGIN_REQUIRED'):self.flow(ui).start()
        self.assertEqual(ui.taps,[])

    def test_standard_reader_removes_stale_dump_before_requesting_new_screen(self):
        calls=[]
        def invoke(*args,**kwargs):
            calls.append(args)
            return 'cat: missing dump' if 'cat' in args else ''
        ui=AdbUI('adb','serial',invoke)
        with self.assertRaisesRegex(FlowError,'AUTO_BAD_UI'):ui.snapshot()
        self.assertIn('rm',calls[0]);self.assertIn('uiautomator',calls[1])

    def setUp(self):
        (ROOT/".build").mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT/".build")
        self.addCleanup(self.tmp.cleanup)
        assert Path(self.tmp.name).resolve().parent == (ROOT/".build").resolve()
        self.ready = Path(self.tmp.name)/"compat.ready"
        self.ready.write_text("123",encoding="ascii")
        self.clock = Clock()
        self.phases = []
    def flow(self, ui, cancelled=lambda: False):
        return ExerciseFlow(ui,self.phases.append,cancelled,self.ready,self.clock,self.clock.sleep)
    def test_delayed_pages_and_complete_flow(self):
        ui = UI(); flow = self.flow(ui)
        flow.start()
        self.assertTrue(flow.started)
        self.assertEqual([s for s,p in ui.taps],[0,1,2,3])
        self.assertGreater(ui.dumps, 10)
        flow.finish()
        self.assertTrue(flow.finished)
        self.assertEqual([s for s,p in ui.taps],[0,1,2,3,4,5])
    def test_end_confirmation_not_repeated_when_result_unknown(self):
        ui = UI(never_end=True); flow = self.flow(ui); flow.start()
        with self.assertRaisesRegex(FlowError,"AUTO_END_UNCONFIRMED"): flow.finish()
        self.assertEqual(sum(s==5 for s,p in ui.taps),1)
        self.assertFalse(flow.finished)
        with self.assertRaisesRegex(FlowError,"AUTO_FINISH_STATE"): flow.finish()
        self.assertEqual(sum(s==5 for s,p in ui.taps),1)
    def test_login_is_not_automated(self):
        ui = UI(login=True)
        with self.assertRaisesRegex(FlowError,"AUTO_LOGIN_REQUIRED"): self.flow(ui).start()
        self.assertFalse(ui.taps)
    def test_cancel_during_load_never_clicks(self):
        ui = UI(); flow = self.flow(ui,lambda: self.clock()>0)
        with self.assertRaisesRegex(FlowError,"AUTO_CANCELLED"): flow.start()
        self.assertFalse(ui.taps)
    def test_missing_compatibility_does_not_open_or_click(self):
        ui = UI(); self.ready.unlink()
        with self.assertRaisesRegex(FlowError,"AUTO_COMPAT_NOT_READY"): self.flow(ui).start()
        self.assertEqual(ui.dumps,0)
    def test_existing_workout_not_taken_over(self):
        ui = UI(); ui.screen=4; ui.delay=0
        with self.assertRaisesRegex(FlowError,"AUTO_EXISTING_WORKOUT"): self.flow(ui).start()
        self.assertFalse(ui.taps)
    def test_no_start_until_timer_runs_and_countdown_hidden(self):
        base = [node("运动中",clickable=False),node(resource="btn_finish")]
        self.assertFalse(running_page(xml(*base,node("00:00:00","tv_duration",clickable=False))))
        self.assertFalse(running_page(xml(*base,node("00:00:01","tv_duration",clickable=False),node(resource="count_down_layout"))))
        self.assertTrue(running_page(xml(*base,node("00:00:01","tv_duration",clickable=False))))
    def test_ambiguous_and_disabled_controls(self):
        with self.assertRaisesRegex(FlowError,"AUTO_AMBIGUOUS_CONTROL"):
            find_control(xml(node("确认结束",x=10),node("确认结束",x=200)),texts=("确认结束",))
        self.assertIsNone(find_control(xml(node("确认结束",enabled=False)),texts=("确认结束",)))
        parent='<node package="'+PACKAGE+'" enabled="true" clickable="true" bounds="[100,200][300,400]">'+node("自由运动",clickable=False)+'</node>'
        self.assertEqual(find_control(xml(parent),texts=("自由运动",)),(200,300))
    def test_loading_timeout_never_blindly_clicks(self):
        ui=UI(); ui.delay=10000
        with self.assertRaisesRegex(FlowError,"AUTO_TIMEOUT_HOME"): self.flow(ui).start()
        self.assertFalse(ui.taps)
    def test_transient_snapshot_unavailable_waits_for_accessible_page(self):
        ui=UI(); original=ui.snapshot; failures=[0]
        def delayed():
            if failures[0]<2:
                failures[0]+=1
                raise OSError("UI is still initializing")
            return original()
        ui.snapshot=delayed
        flow=self.flow(ui); flow.start()
        self.assertTrue(flow.started)
    def test_fast_polling_has_same_clicks_with_less_added_wait(self):
        slow_ui=UI(); slow=self.flow(slow_ui); slow.start(); slow.finish()
        slow_wait=self.clock.now
        fast_clock=Clock(); fast_ui=UI()
        fast=ExerciseFlow(fast_ui,self.phases.append,lambda:False,self.ready,fast_clock,fast_clock.sleep,fast=True)
        fast.start();fast.finish()
        self.assertEqual(fast_ui.taps,slow_ui.taps)
        self.assertLess(fast_clock.now,slow_wait/2)
    def test_json_ready_metadata_preserves_process_guard(self):
        self.ready.write_text(json.dumps({"pid":"999","ui_port":1234,"ui_token":"fixture"}),encoding="ascii")
        with self.assertRaisesRegex(FlowError,"AUTO_COMPAT_NOT_READY"): self.flow(UI()).start()
    def test_fast_snapshot_avoids_adb_dump(self):
        self.ready.write_text(json.dumps({"pid":"123","ui_port":1234,"ui_token":"fixture"}),encoding="ascii")
        def forbidden(*args,**kwargs): raise AssertionError("No ADB dump should be run on the fast path")
        ui=AdbUI(None,None,forbidden,self.ready,True)
        expected=xml(node("开始锻炼"))
        with patch.object(automation,"fast_snapshot",return_value=expected): self.assertEqual(ui.snapshot(),expected)
        self.assertFalse(ui.remote_used)
        ui.close()
    def test_whitelist_guide_is_dismissed_with_back_and_flow_continues(self):
        class GuideUI(UI):
            def __init__(self):
                super().__init__()
                self.guide=True;self.back_calls=0
            def snapshot(self):
                if self.guide: return xml(node('安卓手机后台运行白名单设置方法'), node('白名单',clickable=False))
                return super().snapshot()
            def back(self):
                self.back_calls+=1;self.guide=False
        ui=GuideUI();flow=self.flow(ui);flow.start()
        self.assertTrue(flow.started)
        self.assertEqual(ui.back_calls,1)
        self.assertEqual([s for s,p in ui.taps],[0,1,2,3])
    def test_preflight_does_not_relaunch_when_home_is_already_visible(self):
        class HomeUI(UI):
            def __init__(self):
                super().__init__();self.screen=0;self.delay=0;self.launched=0
            def launch(self): self.launched+=1
        ui=HomeUI();flow=self.flow(ui);flow.preflight()
        self.assertTrue(flow.preflight_complete)
        self.assertEqual(ui.launched,0)
    def test_web_content_falls_back_once_to_accessibility(self):
        self.ready.write_text(json.dumps({"pid":"123","ui_port":1234,"ui_token":"fixture"}),encoding="ascii")
        calls=[]
        expected=xml(node("开始锻炼"))
        def command(*args,**kwargs):
            calls.append(args)
            return expected if "cat" in args else "UI dumped"
        ui=AdbUI("fixture-adb","fixture-device",command,self.ready,True)
        with patch.object(automation,"fast_snapshot",return_value='<hierarchy fallback="accessibility"/>') as read:
            self.assertEqual(ui.snapshot(),expected);self.assertEqual(ui.snapshot(),expected)
            self.assertEqual(read.call_count,1)
        self.assertEqual(sum("uiautomator" in c for c in calls),2)


class ProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Import the actual relay with a non-operational Frida placeholder.
        spec=importlib.util.spec_from_file_location("offline_relay",ROOT/"mumu/relay.py")
        cls.relay=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{"frida":types.SimpleNamespace()}): spec.loader.exec_module(cls.relay)

    def test_position_precedes_start_and_finish_only_after_end(self):
        self.protocol_order(b"ROUTE/3 AUTO 0\n",False)

    def test_fast_protocol_preserves_position_start_end_order(self):
        self.protocol_order(b"ROUTE/4 AUTO 0 FAST\n",True)

    def protocol_order(self,greeting,fast):
        events=[]
        requested=[]
        class Script:
            def on(self,*args): pass
            exports_sync=types.SimpleNamespace(clear=lambda: events.append("clear"))
        class FakeFlow:
            may_have_started=False
            finished=False
            def __init__(self,ui,progress,cancelled,ready,**options): self.progress=progress;requested.append(options.get("fast",False))
            def check(self): pass
            def require_compatibility(self): pass
            def preflight(self): events.append("preflight")
            def start(self):
                events.append("start_ui"); self.may_have_started=True
            def finish(self): events.append("finish_ui"); self.finished=True
        class FakeUI:
            def __init__(self,*args): pass
            def close(self): pass
        class Instant:
            now=0
            def monotonic(self): self.now+=4;return self.now
            def sleep(self,t): pass
        relay=self.relay.GpsRelay(Script(),None,2)
        def fake_forward(fix,ack=None):
            events.append(("fix",fix[2]))
            if ack: ack()
        relay.forward=fake_forward
        server,client=socket.socketpair()
        client.settimeout(2)
        errors=[]
        def serve():
            try:
                with server: relay.replay(server,Path("absent-baseline-file"))
            except Exception as exc: errors.append(exc)
        with patch.object(self.relay,"ExerciseFlow",FakeFlow),patch.object(self.relay,"AdbUI",FakeUI),patch.object(self.relay,"time",Instant()):
            worker=threading.Thread(target=serve);worker.start()
            with client,client.makefile("rb") as reader:
                client.sendall(greeting)
                self.assertEqual(reader.readline(),b"OK\n")
                client.sendall(b"PREPARE 30.5 114.4 0 90\n")
                while reader.readline()!=b"OK\n": pass
                self.assertEqual(events,['preflight',('fix',0.0),'start_ui'])
                client.sendall(b"FIX 30.5 114.4 2.7 90\n")
                self.assertEqual(reader.readline(),b"OK\n")
                self.assertNotIn("finish_ui",events)
                client.sendall(b"END\n")
                self.assertEqual(reader.readline(),b"OK\n")
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertFalse(errors)
        self.assertEqual(requested,[fast])
        self.assertEqual(events,['preflight',('fix',0.0),'start_ui',('fix',2.7),('fix',0),'finish_ui','clear'])

    def test_disconnect_does_not_submit_or_jump_away_from_active_workout(self):
        events=[]
        class Script:
            def on(self,*args): pass
            exports_sync=types.SimpleNamespace(clear=lambda: events.append("clear"))
        class FakeFlow:
            may_have_started=False; finished=False
            def __init__(self,ui,progress,cancelled,ready,**options): self.progress=progress
            def check(self): pass
            def require_compatibility(self): pass
            def preflight(self): events.append("preflight")
            def start(self): self.may_have_started=True;events.append("start_ui")
            def finish(self): events.append("UNEXPECTED_FINISH")
        class FakeUI:
            def __init__(self,*args): pass
            def close(self): events.append("ui_closed")
        class Instant:
            now=0
            def monotonic(self): self.now+=4;return self.now
            def sleep(self,t): pass
        relay=self.relay.GpsRelay(Script(),None,2)
        def fake_forward(fix,ack=None):
            events.append("position")
            if ack: ack()
        relay.forward=fake_forward
        server,client=socket.socketpair();client.settimeout(2)
        errors=[]
        def serve():
            try:
                with server:relay.replay(server,Path("offline-baseline"))
            except Exception as exc:errors.append(exc)
        with patch.object(self.relay,"ExerciseFlow",FakeFlow),patch.object(self.relay,"AdbUI",FakeUI),patch.object(self.relay,"time",Instant()),patch.object(self.relay,"previous_position",lambda p:(1,2)),patch.object(self.relay,"send_position",lambda *args:events.append("UNEXPECTED_RESTORE")):
            worker=threading.Thread(target=serve);worker.start()
            with client,client.makefile("rb") as reader:
                client.sendall(b"ROUTE/3 AUTO 0\n");self.assertEqual(reader.readline(),b"OK\n")
                client.sendall(b"PREPARE 30.5 114.4 0 90\n")
                self.assertEqual(reader.readline(),b"WAIT POSITION\n")
                self.assertEqual(reader.readline(),b"OK\n")
                # Stop closes the connection; it is not END/completion.
            worker.join(2)
        self.assertFalse(errors)
        self.assertFalse(worker.is_alive())
        self.assertEqual(events,["preflight","position","start_ui","clear","ui_closed"])


class BridgeTests(unittest.TestCase):
    def test_local_snapshot_is_authenticated_and_read_only(self):
        calls=[]
        data=xml(node("开始锻炼"))
        script=types.SimpleNamespace(exports_sync=types.SimpleNamespace(ui_snapshot=lambda:(calls.append("read") or data)))
        bridge=UiBridge(script,123)
        try:
            self.assertEqual(bridge_snapshot(bridge.metadata),data)
            invalid=dict(bridge.metadata,ui_token="invalid")
            with self.assertRaisesRegex(ValueError,"unavailable"):bridge_snapshot(invalid)
            with socket.create_connection(("127.0.0.1",bridge.metadata["ui_port"])) as connection:
                connection.sendall((json.dumps({"token":bridge.token,"command":"tap"})+"\n").encode())
                with connection.makefile("rb") as reader: response=json.loads(reader.readline())
                self.assertFalse(response["ok"])
            self.assertEqual(calls,["read"])
        finally:bridge.close()


if __name__=="__main__": unittest.main()

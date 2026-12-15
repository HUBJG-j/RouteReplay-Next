from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'mumu'));sys.path.insert(0,str(ROOT/'desktop'))
from startup import wait_readable_startup, StartupError
from automation import FlowError

class FakeTime:
    def __init__(self):self.now=0
    def clock(self):return self.now
    def sleep(self,seconds):self.now+=seconds

class StartupTests(unittest.TestCase):
    def check(self,ui,timeout=10):
        timer=FakeTime()
        return wait_readable_startup(ui,lambda:None,lambda _:None,clock=timer.clock,sleep=timer.sleep,timeout=timeout)

    def test_readable_welcome_is_returned_without_clicking(self):
        class UI:
            def pid(self):return '123'
            def snapshot(self):return '<hierarchy><node package="net.crigh.hzkjsport" enabled="true" clickable="true" resource-id="net.crigh.hzkjsport:id/btn_agree"/></hierarchy>'
        self.assertIn('btn_agree',self.check(UI()))

    def test_pid_churn_is_rejected(self):
        class UI:
            count=100
            def pid(self):self.count+=1;return str(self.count)
            def snapshot(self):return '<hierarchy/>'
        with self.assertRaisesRegex(StartupError,'连续重启'):self.check(UI())

    def test_transient_restarts_and_unreadable_ui_can_recover_within_deadline(self):
        timer=FakeTime()
        class UI:
            def pid(self):return str(100+int(min(timer.now,7)))
            def snapshot(self):
                if timer.now<7:return 'cat: dump.xml: No such file or directory'
                return '<hierarchy><node package="net.crigh.hzkjsport" enabled="true" clickable="true" resource-id="net.crigh.hzkjsport:id/btn_agree"/></hierarchy>'
        xml=wait_readable_startup(UI(),lambda:None,lambda _:None,clock=timer.clock,sleep=timer.sleep,timeout=15)
        self.assertIn('btn_agree',xml)
        self.assertGreaterEqual(timer.now,7)

    def test_briefly_visible_page_then_crash_is_not_startup_success(self):
        timer=FakeTime()
        class UI:
            def pid(self):return '123' if timer.now<2 else ''
            def snapshot(self):return '<hierarchy><node package="net.crigh.hzkjsport" enabled="true" clickable="true"/></hierarchy>'
        with self.assertRaises(StartupError):
            wait_readable_startup(UI(),lambda:None,lambda _:None,clock=timer.clock,sleep=timer.sleep,timeout=10)

    def test_restart_resets_stability_window(self):
        timer=FakeTime()
        class UI:
            def pid(self):return '123' if timer.now<3 else '456'
            def snapshot(self):return '<hierarchy><node package="net.crigh.hzkjsport" enabled="true" clickable="true"/></hierarchy>'
        wait_readable_startup(UI(),lambda:None,lambda _:None,clock=timer.clock,sleep=timer.sleep,timeout=15)
        self.assertGreaterEqual(timer.now,8)

    def test_missing_or_invalid_dump_is_not_a_login_success(self):
        class UI:
            def pid(self):return '123'
            def snapshot(self):return 'cat: dump.xml: No such file or directory'
        with self.assertRaisesRegex(StartupError,'不可读取'):self.check(UI())

    def test_stable_pid_with_empty_screen_is_not_ready(self):
        class UI:
            def pid(self):return '123'
            def snapshot(self):return '<hierarchy/>'
        with self.assertRaisesRegex(StartupError,'可交互界面'):self.check(UI())

if __name__=='__main__':unittest.main()

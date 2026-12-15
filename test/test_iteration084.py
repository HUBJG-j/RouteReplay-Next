"""Behavior regressions for pace-derived bounds, lost navigation and isolated profiles."""
from pathlib import Path
import importlib.util
import json
import socket
import sys
import tempfile
import threading
import types
import unittest
import urllib.request
import urllib.error
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'desktop'),str(ROOT/'mumu'),str(ROOT/'test')]
from core import Workflow, validated, pace_bounds
from profiles import Profiles
from server import make_server
from test_desktop import settings
from test_automation import UI, Clock, xml, node
from automation import ExerciseFlow, FlowError


class IterationTests(unittest.TestCase):
    def test_pace_interval_limits_and_exact_conversion(self):
        for seconds in (36,36.001,37,60,360,599,3600):
            low,high=pace_bounds(seconds)
            mean=3600/seconds
            self.assertTrue(0<low<=mean<=high<=100)
            if seconds>36:self.assertTrue(low<mean<high)
        self.assertAlmostEqual(3600/pace_bounds(360)[0],378)
        self.assertAlmostEqual(3600/pace_bounds(360)[1],342)
        self.assertEqual(pace_bounds(36),(100,100))
        for value in (0,35,3601,float('nan'),float('inf'),True,None):
            with self.assertRaises(ValueError):pace_bounds(value)

    def test_legacy_state_retains_latest_version_without_disabled_warning(self):
        with tempfile.TemporaryDirectory() as folder:
            w=Workflow(ROOT,folder)
            data=settings();data['sports_version']='1.2.1'
            w.state.update(job='c'*32,phase='simulation',config=data)
            w.save()
            restored=Workflow(ROOT,folder)
            self.assertEqual(restored.state['job'],'c'*32)
            self.assertEqual(restored.state['phase'],'paused')
            self.assertEqual(restored.state['config']['sports_version'],'1.2.1')
            self.assertNotIn('已禁用',restored.state['message'])

    def test_profiles_have_independent_state_and_cannot_quit_other_running_job(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Profiles(ROOT,folder)
            first,second=p.get('one'),p.get('two')
            first.state.update(job='a'*32,config=settings(),phase='simulation');first.save()
            second.state.update(job='b'*32,config=settings(),phase='complete');second.save()
            self.assertNotEqual(first.data_dir,second.data_dir)
            second.stop_remote=lambda:None;second.cleanup=lambda:None
            second.stop()
            self.assertEqual(first.state['phase'],'simulation')
            self.assertFalse(first.cancel.is_set())
            self.assertFalse(p.can_quit())
            for name in ('../one','','a'*33,'a/b'):
                with self.assertRaises(ValueError):p.get(name)

    def test_same_instance_cannot_be_claimed_and_other_instances_get_distinct_ports(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Profiles(ROOT,folder);one,two=p.get('one'),p.get('two')
            one.home=two.home=str(ROOT);one.index=two.index='6'
            try:
                one.reserve_instance()
                with self.assertRaisesRegex(RuntimeError,'另一个配置'):two.reserve_instance()
                two.index='0006'
                with self.assertRaisesRegex(RuntimeError,'另一个配置'):two.reserve_instance()
                two.index='14';two.reserve_instance()
                self.assertNotEqual(one.relay_port,two.relay_port)
                self.assertNotEqual(one.helper_port,two.helper_port)
                self.assertNotEqual(one.relay_port,one.helper_port)
                one.release_instance();two.release_instance()
                two.index='6';two.reserve_instance()
            finally:
                one.release_instance();two.release_instance()

    def test_http_profile_routing_and_invalid_names(self):
        with tempfile.TemporaryDirectory() as folder:
            server=make_server(ROOT,folder)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                server.profiles.get('one').state['message']='ONE'
                server.profiles.get('two').state['message']='TWO'
                def request(path):
                    return urllib.request.urlopen(urllib.request.Request(
                        'http://127.0.0.1:'+str(server.server_port)+path,
                        headers={'Authorization':'Bearer '+server.token}))
                for name in ('one','two'):
                    with request('/api/state?profile='+name) as response:
                        self.assertEqual(json.load(response)['message'],name.upper())
                with self.assertRaises(urllib.error.HTTPError) as caught:request('/api/state?profile=../bad')
                self.assertEqual(caught.exception.code,400)
            finally:
                server.shutdown();server.server_close();thread.join()

    def flow(self,ui,folder):
        ready=Path(folder)/'ready';ready.write_text('123',encoding='ascii')
        clock=Clock()
        return ExerciseFlow(ui,lambda _:None,lambda:False,ready,clock,clock.sleep)

    def test_lost_navigation_click_is_retried_only_on_source_page(self):
        class LostClick(UI):
            def __init__(self):super().__init__();self.dropped=False
            def tap(self,position):
                if self.screen==1 and not self.dropped:
                    self.dropped=True;self.taps.append((self.screen,position));return
                super().tap(position)
        with tempfile.TemporaryDirectory() as folder:
            ui=LostClick();flow=self.flow(ui,folder);flow.start()
            self.assertTrue(flow.started)
            self.assertEqual([n for n,p in ui.taps],[0,1,1,2,3])

    def test_stuck_source_stops_after_three_clicks(self):
        class Stuck(UI):
            def tap(self,position):self.taps.append((self.screen,position))
        with tempfile.TemporaryDirectory() as folder:
            ui=Stuck();flow=self.flow(ui,folder)
            with self.assertRaisesRegex(FlowError,'NAVIGATION_STUCK'):flow.start()
            self.assertEqual(len(ui.taps),3)

    def test_lost_start_is_never_retried(self):
        class LostStart(UI):
            def tap(self,position):
                if self.screen==3:self.taps.append((3,position));return
                super().tap(position)
        with tempfile.TemporaryDirectory() as folder:
            ui=LostStart();flow=self.flow(ui,folder)
            with self.assertRaisesRegex(FlowError,'TIMEOUT_RUNNING'):flow.start()
            self.assertEqual([n for n,p in ui.taps],[0,1,2,3])

    def test_data_invalid_message_stops_without_any_click(self):
        with tempfile.TemporaryDirectory() as folder:
            ui=UI();ui.snapshot=lambda:xml(node('本次运动数据无效，请重新检查'))
            flow=self.flow(ui,folder)
            with self.assertRaisesRegex(FlowError,'AUTO_DATA_INVALID'):flow.start()
            self.assertEqual(ui.taps,[])

    def test_guest_port_maps_to_distinct_host_ports(self):
        spec=importlib.util.spec_from_file_location('isolated_relay',ROOT/'mumu/relay.py')
        relay=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{'frida':types.SimpleNamespace()}):spec.loader.exec_module(relay)
        calls=[]
        relay.invoke=lambda *a,**kw:(calls.append(a) or '')
        for index in (6,14):
            relay.PORT=17331+index
            relay.ensure_reverse('adb','serial'+str(index))
        mappings=[a for a in calls if '--no-rebind' in a]
        self.assertEqual([a[-2:] for a in mappings],[('tcp:17331','tcp:17337'),('tcp:17331','tcp:17345')])
        # A mapping owned by a different relay must fail instead of being overwritten.
        relay.invoke=lambda *a,**kw:'serial tcp:17331 tcp:9999'
        with self.assertRaises(RuntimeError):relay.ensure_reverse('adb','serial14')


if __name__=='__main__':unittest.main()

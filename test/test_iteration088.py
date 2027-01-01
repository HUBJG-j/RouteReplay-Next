"""Account binding, task continuation, concurrent tabs and operation isolation."""
import json
import subprocess
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'desktop'),str(ROOT/'test')]
from core import Workflow,sports_installation_matches,validated,OWN
from profiles import Profiles,SettingsConflict
from server import make_server
from test_desktop import settings
from test_profiles086 import draft


class Iteration088Tests(unittest.TestCase):
    def test_latest_upgrade_is_allowed_on_an_existing_old_installation(self):
        self.assertFalse(sports_installation_matches('versionName=1.1.0\nprimaryCpuAbi=armeabi-v7a','1.2.1',True))
        self.assertFalse(sports_installation_matches('','1.2.1',False))
        self.assertTrue(sports_installation_matches('versionName=1.2.1\nprimaryCpuAbi=arm64-v8a','1.2.1',True))

    def test_failed_preflight_does_not_close_an_already_open_account_vm(self):
        with tempfile.TemporaryDirectory() as folder:
            w=Workflow(ROOT,folder);cfg=settings();cfg['sports_version']='1.2.1'
            w.root=Path(folder)
            w.state.update(job='e'*32,phase='checking',config=validated(cfg))
            w.discover=lambda *_:setattr(w,'home',str(ROOT)) or True
            w.ensure_manager=lambda:None;w.package=lambda _:True
            w.cleanup=lambda:None
            w.exit_mumu=lambda:self.fail('Preflight rejection must preserve an already-running VM')
            device={'index':'6','android_version':'12.0','is_process_started':True,
                    'is_android_started':True,'adb_host_ip':'127.0.0.1','adb_port':12345}
            def cli(*args,**kwargs):
                if args==('version',):return {'version':'6.8.21'}
                if args==('main','engine','state'):return {'return':{'12':{'installed':True}}}
                if args==('info','--vmindex','all'):return {'6':device}
                if args==('info','--vmindex','6'):return device
                self.fail('Unexpected MuMu mutation: '+repr(args))
            w.cli=cli
            def adb(*args,**kwargs):
                if args==('shell','dumpsys','user'):return subprocess.CompletedProcess(args,0,stdout='  State: RUNNING_UNLOCKED\n',stderr='')
                return subprocess.CompletedProcess(args,0,stdout='versionCode=11' if args[-1]==OWN else
                       'versionName=1.1.0\nprimaryCpuAbi=armeabi-v7a',stderr='')
            w.adb=adb
            with patch('core.require_desktop_context'), patch('core.run',return_value=subprocess.CompletedProcess([],0,stdout='',stderr='')):
                w.execute()
            self.assertEqual(w.state['phase'],'failed')
            self.assertIn('缺失',w.state['message'])

    def test_cleanup_timeout_keeps_ownership_and_blocks_new_job(self):
        class HangingBridge:
            def wait(self,timeout):raise subprocess.TimeoutExpired('helper',timeout)
        with tempfile.TemporaryDirectory() as folder:
            p=Profiles(ROOT,folder);one=p.get('one');two=p.get('two')
            one.home=two.home=str(ROOT);one.index=two.index='6'
            one.state.update(job='a'*32,phase='failed',config=settings())
            log=Path(folder)/'helper.err';log.write_text('')
            one.processes['helper']=(HangingBridge(),Path(folder)/'helper.stop',log,log)
            one.reserve_instance()
            try:
                with self.assertRaisesRegex(RuntimeError,'清理超时'):one.cleanup()
                self.assertFalse(p.can_quit())
                with self.assertRaisesRegex(ValueError,'清理'):one.start(settings(),new=True)
                with self.assertRaisesRegex(RuntimeError,'另一个配置'):two.reserve_instance()
            finally:one.release_instance()

    def test_new_job_keeps_binding_but_clears_job_flags(self):
        with tempfile.TemporaryDirectory() as folder:
            w=Workflow(ROOT,folder)
            w.state.update(job='a'*32,phase='complete',config=settings(),
                           resolved_instance='6',resolved_home=str(ROOT),resolved_created=123,
                           start_command_sent=True,preserve_instance=True)
            w.execute=lambda:None
            w.start(settings(),new=True);w.thread.join()
            self.assertNotEqual(w.state['job'],'a'*32)
            self.assertNotIn('start_command_sent',w.state)
            self.assertNotIn('preserve_instance',w.state)
            restored=Workflow(ROOT,folder);restored.home=str(ROOT)
            self.assertEqual(restored.remembered_instance([{'index':6,'created_timestamp':123}]),'6')
            for devices in ([],[{'index':6,'created_timestamp':456}]):
                with self.assertRaises(RuntimeError):restored.remembered_instance(devices)
            restored.home=str(ROOT/'other')
            with self.assertRaisesRegex(RuntimeError,'目录已变化'):
                restored.remembered_instance([{'index':6,'created_timestamp':123}])

    def test_resume_uses_immutable_original_config_and_rejects_terminal_job(self):
        with tempfile.TemporaryDirectory() as folder:
            w=Workflow(ROOT,folder);original=settings()
            w.state.update(job='a'*32,phase='paused',config=original)
            with patch.object(w,'start') as start:
                w.resume();start.assert_called_once_with(original)
            for phase in ('complete','failed','cancelled'):
                w.state['phase']=phase
                with self.assertRaises(ValueError):w.resume()

    def test_profile_case_alias_cannot_split_account_state(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Profiles(ROOT,folder)
            self.assertIs(p.get('Alice'),p.get('ALICE'))
            with self.assertRaises(ValueError): p.get('default')
            with self.assertRaises(ValueError): p.get('DEFAULT')
            p.save_settings('ALICE',draft())
            self.assertEqual(p.settings('Alice')['draft'],draft())
            self.assertEqual(p.names(),['Alice'])

    def test_two_windows_conflict_leaves_newer_saved_values_intact(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Profiles(ROOT,folder);one=draft();two=draft();two['values']['km']='8'
            first=p.save_settings('one',one,expected_revision=0)
            self.assertEqual(first['revision'],1)
            with self.assertRaises(SettingsConflict):p.save_settings('one',two,expected_revision=0)
            self.assertEqual(p.settings('one')['draft'],one)
            self.assertEqual(p.save_settings('one',two,expected_revision=1)['revision'],2)

    def test_http_guard_rejects_simultaneous_compat_start_and_quit(self):
        with tempfile.TemporaryDirectory() as folder:
            server=make_server(ROOT,folder);entered=threading.Event();release=threading.Event()
            worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
            base='http://127.0.0.1:'+str(server.server_port)
            def request(path,data,revision=None):
                headers={'Authorization':'Bearer '+server.token,'Content-Type':'application/json'}
                if revision is not None:headers['If-Match']=str(revision)
                try:
                    with urllib.request.urlopen(urllib.request.Request(base+'/api/'+path,
                         data=json.dumps(data).encode(),headers=headers),timeout=5) as response:
                        return response.status,json.load(response)
                except urllib.error.HTTPError as error:
                    return error.code,json.load(error)
            def compat(*args):
                entered.set();release.wait(5)
                return 200,{'ok':True,'message':'done'}
            try:
                status,record=request('settings?profile=one',draft(),0)
                self.assertEqual(status,200);self.assertEqual(record['settings']['revision'],1)
                self.assertEqual(request('settings?profile=one',draft(),0)[0],409)
                with patch('server.latest_compat_response',side_effect=compat):
                    replies=[]
                    action=threading.Thread(target=lambda:replies.append(request('latest-compat',{'action':'open'})))
                    action.start();self.assertTrue(entered.wait(2))
                    for path,data in [('latest-compat',{'action':'restore'}),('new?profile=one',settings()),('quit',{})]:
                        self.assertEqual(request(path,data)[0],409)
                    release.set();action.join(3);self.assertEqual(replies[0][0],200)
                w=server.profiles.get('two');w.busy=True
                with patch('server.latest_compat_response',side_effect=AssertionError('must not run')):
                    self.assertEqual(request('latest-compat',{'action':'open'})[0],409)
                w.busy=False;w.state.update(job='b'*32,phase='paused',config=settings())
                with patch.object(w,'start') as start:
                    self.assertEqual(request('resume?profile=two',{})[0],200)
                    start.assert_called_once_with(w.state['config'])
                rows=server.profiles.overview()
                self.assertEqual(next(r for r in rows if r['name']=='two')['instance'],'6')
            finally:
                release.set();server.shutdown();server.server_close();worker.join()


if __name__=='__main__':unittest.main()

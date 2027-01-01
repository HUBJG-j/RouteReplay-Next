import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'desktop'))
import core
from core import Workflow, validated, sports_installation_matches, command_environment, pace_bounds
from profiles import Profiles
from server import make_server
sys.path.insert(0,str(ROOT/'mumu'))
from automation import AdbUI


def settings():
    return dict(points=[[30.5122,114.4136],[30.5123,114.4137],[30.5121,114.4138]],km=3,
                pace_seconds=360,low=pace_bounds(360)[0],high=pace_bounds(360)[1],deviation=0,ramp=0,loop=True,direction=0,
                random_start=True,orientation=False,automatic=True,fast=True,instance='6',mumu_home='',sports_version='1.1.0')


class DesktopTests(unittest.TestCase):
    def test_manager_cold_start_waits_only_for_readiness(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);calls=[];attempts=[0]
            def cli(*args):
                calls.append(args)
                if args==('main','launch'):return {}
                attempts[0]+=1
                if attempts[0]==1:raise RuntimeError('service starting')
                return {'return':{'12':{'installed':True}}}
            workflow.cli=cli;workflow.wait=lambda _:None
            workflow.ensure_manager()
            self.assertEqual(calls.count(('main','launch')),1)
            self.assertEqual(attempts[0],2)
    def test_concurrent_manager_startup_is_serialized(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            state={'ready':False};guard=threading.Lock();active=[0];peak=[0];launches=[0]
            def cli(*args):
                if args==('main','launch'):
                    with guard:
                        active[0]+=1;peak[0]=max(peak[0],active[0]);launches[0]+=1
                    time.sleep(.2);state['ready']=True
                    with guard:active[0]-=1
                    return {}
                if args==('main','engine','state'):
                    if not state['ready']:raise RuntimeError('service starting')
                    return {'return':{'12':{'installed':True}}}
                raise AssertionError(args)
            workflows=[Workflow(ROOT,first),Workflow(ROOT,second)]
            for workflow in workflows:
                workflow.cli=cli;workflow.wait=lambda _:None
            errors=[]
            def run(workflow):
                try:workflow.ensure_manager()
                except Exception as error:errors.append(error)
            threads=[threading.Thread(target=run,args=(workflow,)) for workflow in workflows]
            for thread in threads:thread.start()
            for thread in threads:thread.join()
            self.assertEqual(errors,[])
            self.assertEqual(peak[0],1)
            self.assertEqual(launches[0],2)
    def test_manager_launch_timeout_is_resolved_by_readiness(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);state={'ready':False}
            def cli(*args):
                if args==('main','launch'):
                    state['ready']=True
                    raise subprocess.TimeoutExpired(['mumu-cli','main','launch'],30)
                if args==('main','engine','state'):return {'return':{'12':{}}}
                raise AssertionError(args)
            workflow.cli=cli;workflow.wait=lambda _:None
            workflow.ensure_manager()
    def test_wait_user_unlocked_waits_for_running_unlocked(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);calls=[]
            def adb(*args,**kwargs):
                calls.append(args)
                text='  State: RUNNING_LOCKED\n' if len(calls)<3 else '  State: RUNNING_UNLOCKED\n'
                return subprocess.CompletedProcess(['adb',*args],0,text,'')
            workflow.adb=adb;workflow.wait=lambda _:None
            workflow.wait_user_unlocked(timeout=5)
            self.assertEqual(len(calls),3)
            self.assertEqual(calls[0],('shell','dumpsys','user'))
            self.assertEqual(calls[1],('shell','dumpsys','user'))
    def test_unlock_wait_uses_requested_step_and_keeps_done_instance(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);calls=[]
            workflow.state['steps']={'instance':{'status':'done','message':'ready'}}
            def adb(*args,**kwargs):
                calls.append(args)
                text='  State: RUNNING_LOCKED\n' if len(calls)<3 else '  State: RUNNING_UNLOCKED\n'
                return subprocess.CompletedProcess(['adb',*args],0,text,'')
            workflow.adb=adb;workflow.wait=lambda _:None
            workflow.state['phase']='login'
            workflow.wait_user_unlocked(timeout=5,step_name='login')
            self.assertEqual(workflow.state['steps']['instance'],{'status':'done','message':'ready'})
            self.assertEqual(workflow.state['steps']['login']['message'],'等待 Android 用户解锁与系统启动完成…')
    def test_process_tracker_records_timeout_and_journal(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder)
            with self.assertRaises(subprocess.TimeoutExpired):
                core.run([sys.executable,'-c','import time; time.sleep(5)'],timeout=1,tracker=workflow.tracker,stage='mumu')
            recent=workflow.tracker.history()
            self.assertEqual(len(recent),1)
            entry=recent[0]
            self.assertEqual(entry['status'],'timeout')
            self.assertTrue(entry['timed_out'])
            self.assertEqual(entry['stage'],'mumu')
            self.assertIsInstance(entry['pid'],int)
            self.assertIn('timed out',entry['error'])
            self.assertEqual(workflow.tracker.running(),[])
            journal=(Path(folder)/'diagnostics.jsonl').read_text('utf8')
            self.assertIn('command_start',journal)
            self.assertIn('command_end',journal)
            self.assertIn('timeout',journal)
    def test_diagnostics_and_log_endpoints(self):
        with tempfile.TemporaryDirectory() as folder:
            server=make_server(ROOT,Path(folder))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            self.addCleanup(thread.join,3);self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
            base='http://127.0.0.1:'+str(server.server_port)
            workflow=server.profiles.get('one');job='a'*32
            workflow.state.update(job=job,phase='failed',message='Command timed out',error='mumu-cli timed out after 30 seconds')
            workflow.state['steps']={'mumu':{'status':'running','message':'等待 MuMu 主程序'}}
            workflow.save()
            entry=workflow.tracker.start(['mumu-cli.exe','main','launch'],stage='checking');workflow.tracker.attach(entry,4321)
            log_dir=Path(folder)/'profiles'/'one'/'jobs'/job;log_dir.mkdir(parents=True)
            (log_dir/'relay.log').write_text('relay started\n',encoding='utf8')
            (log_dir/'secret.txt').write_text('no',encoding='utf8')
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def get(path):
                with opener.open(urllib.request.Request(base+path,headers={'Authorization':'Bearer '+server.token})) as response:return json.load(response)
            data=get('/api/diagnostics?profile=one')
            self.assertEqual(data['error'],'mumu-cli timed out after 30 seconds')
            self.assertEqual(data['running'][0]['pid'],4321)
            self.assertIn('relay started',data['logs']['relay.log']['tail'])
            self.assertEqual(data['recent'][-1]['label'],'mumu-cli.exe main launch')
            procs=get('/api/processes')
            self.assertTrue(any(p['profile']=='one' and p['pid']==4321 for p in procs['processes']))
            log=get('/api/logs?profile=one&job='+job+'&file=relay.log')
            self.assertIn('relay started',log['tail'])
            with self.assertRaises(urllib.error.HTTPError) as denied:get('/api/logs?profile=one&job='+job+'&file=secret.txt')
            self.assertEqual(denied.exception.code,400)
    def test_batch_status_merges_live_state_and_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            profiles=Profiles(ROOT,folder);request='b'*32
            profiles.batch_requests={request:{'request_id':request,'profiles':['one'],'accepted':True,'created':1000.0,'results':[{'name':'one','status':'started','message':'已按参数发起启动'}]}}
            workflow=profiles.get('one')
            workflow.state.update(job='c'*32,phase='failed',message='Command timed out',error='full details',busy=False)
            entry=workflow.tracker.start(['mumu-cli.exe','main','launch'],stage='checking');workflow.tracker.attach(entry,99)
            status=profiles.batch_status(request)
            self.assertTrue(status['available'])
            row=status['rows'][0]
            self.assertEqual(row['dispatch_status'],'started')
            self.assertEqual(row['phase'],'failed')
            self.assertEqual(row['error'],'full details')
            self.assertEqual(row['message'],'Command timed out')
            self.assertEqual(row['processes'][0]['pid'],99)
            self.assertEqual(profiles.batch_status()['request_id'],request)
            with self.assertRaises(ValueError):profiles.batch_status('z'*32)
    def test_full_exit_is_verified_and_clears_stale_serial(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);workflow.home='F:/MuMu';workflow.index='8';workflow.serial='serial'
            calls=[]
            workflow.cli=lambda *a,**k:(calls.append(a) or {'is_android_started':False})
            workflow.exit_mumu()
            self.assertEqual(calls[0],('control','--vmindex','8','shutdown'))
            self.assertFalse(any('main' in call for call in calls))
            self.assertEqual(workflow.serial,'')
            self.assertTrue(workflow.state['mumu_exit']['complete'])

    def test_full_exit_preserves_ambiguous_or_existing_workout(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);workflow.home='F:/MuMu';workflow.index='8'
            workflow.ps=lambda *a,**k:self.fail('Must not close an instance with an unhandled workout')
            for field in ('start_command_sent','preserve_instance'):
                workflow.state={field:True,'phase':'failed'}
                with self.assertRaisesRegex(RuntimeError,'运动'):workflow.exit_mumu()

    def test_windows_powershell_does_not_inherit_other_module_paths(self):
        original=os.environ.get('PSMODULEPATH')
        try:
            os.environ['PSMODULEPATH']='parent-powershell7-modules'
            self.assertFalse(any(k.casefold()=='psmodulepath' for k in command_environment('powershell.exe')))
            self.assertEqual(command_environment('powershell.exe')['ROUTE_PYTHON'],sys.executable)
            self.assertTrue(any(k.casefold()=='psmodulepath' for k in command_environment('adb.exe')))
        finally:
            if original is None:os.environ.pop('PSMODULEPATH',None)
            else:os.environ['PSMODULEPATH']=original

    def test_compatibility_mode_never_silently_downgrades(self):
        with self.assertRaisesRegex(RuntimeError,'不会覆盖降级'):
            sports_installation_matches('versionName=1.2.1\nprimaryCpuAbi=arm64-v8a','1.1.0',True)
        self.assertTrue(sports_installation_matches('versionName=1.1.0\nprimaryCpuAbi=armeabi-v7a','1.1.0',True))
        self.assertFalse(sports_installation_matches('versionName=1.2.1\nprimaryCpuAbi=armeabi-v7a','1.2.1',True))

    def test_old_settings_default_compatibility_and_new_version_is_enabled(self):
        old=settings();old.pop('sports_version')
        self.assertEqual(validated(old)['sports_version'],'1.1.0')
        old['sports_version']='1.1.0'
        self.assertEqual(validated(old)['sports_version'],'1.1.0')
        old['sports_version']='1.2.1'
        self.assertEqual(validated(old)['sports_version'],'1.2.1')

    def test_watchdog_pids_are_not_used_as_application(self):
        table='PID PPID\n100 2\n101 100\n102 100\n'
        def invoke(*args,**kwargs):return table if 'ps' in args else '100 101 102'
        self.assertEqual(AdbUI('adb','serial',invoke).pid(),'100')
        table='PID PPID\n100 2\n101 3\n102 100\n'
        self.assertEqual(AdbUI('adb','serial',invoke).pid(),'')

    def test_non_finite_and_bool_numeric_rejected(self):
        for value in [float('nan'),float('inf'),True]:
            data=settings();data['km']=value
            with self.assertRaises(ValueError): validated(data)

    def test_speed_bounds_derived_from_pace_ignoring_removed_fields(self):
        data=settings(); data['high']=10
        self.assertAlmostEqual(validated(data)['high'],3600/(360*.95))
        data['low']=data['high']=10
        self.assertAlmostEqual(validated(data)['low'],3600/(360*1.05))

    def test_route_and_instance_rejected(self):
        for key,value in [('points',[[1,1],[1,1]]),('points',[[91,0],[1,1]]),('instance','6 & erase')]:
            data=settings();data[key]=value
            with self.assertRaises(ValueError): validated(data)

    def test_completed_job_is_not_repeated(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);workflow.state.update(job='a'*32,phase='complete',config=settings())
            workflow.execute=lambda:self.fail('Completed run must not be executed')
            workflow.start(settings())
            self.assertFalse(workflow.busy)

    def test_existing_job_requires_original_parameters(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);workflow.state.update(job='a'*32,phase='paused',config=settings())
            changed=settings();changed['km']=5
            with self.assertRaises(ValueError):workflow.start(changed)

    def test_restart_retains_job_and_requires_inspection(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);workflow.state.update(job='b'*32,phase='simulation',config=settings());workflow.save()
            restarted=Workflow(ROOT,folder)
            self.assertEqual(restarted.state['job'],'b'*32)
            self.assertEqual(restarted.state['phase'],'paused')
            self.assertEqual(restarted.state['config'],settings())

    def test_stop_cleans_bridges_even_when_remote_status_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(ROOT,folder);called=[]
            def broken():raise RuntimeError('offline')
            workflow.stop_remote=broken;workflow.cleanup=lambda:called.append('cleaned')
            workflow.stop()
            self.assertEqual(called,['cleaned'])
            self.assertEqual(workflow.state['phase'],'failed')

    def test_http_requires_token_host_and_origin(self):
        with tempfile.TemporaryDirectory() as folder:
            server=make_server(ROOT,Path(folder))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            base='http://127.0.0.1:'+str(server.server_port)
            try:
                for headers in [{},{'Authorization':'Bearer wrong'},
                                {'Authorization':'Bearer '+server.token,'Origin':'https://example.com'},
                                {'Authorization':'Bearer '+server.token,'Host':'example.com'}]:
                    with self.assertRaises(urllib.error.HTTPError) as caught:
                        urllib.request.urlopen(urllib.request.Request(base+'/api/state',headers=headers))
                    self.assertEqual(caught.exception.code,403)
                server.profiles.get('one')
                req=urllib.request.Request(base+'/api/state?profile=one',headers={'Authorization':'Bearer '+server.token})
                with urllib.request.urlopen(req) as response:
                    self.assertEqual(json.load(response)['phase'],'idle')
                    self.assertEqual(response.headers['Cache-Control'],'no-store')
            finally:
                server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()

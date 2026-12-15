from pathlib import Path
import concurrent.futures,copy,json,sys,tempfile,threading,unittest,urllib.error,urllib.request
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'desktop'))
from profiles import Profiles,saved_configuration
from server import make_server

def draft(index='15',km='2.1',pace='4:10'):
    return {'points':[[30.51,114.4],[30.52,114.41]],'values':{'km':km,'pace':pace,'deviation':'0','ramp':'0','loop':'true','direction':'0','instance':index,'mumu_home':'F:/MuMu','sports_version':'1.2.1','preset':''},'flags':{'random_start':True,'orientation':False,'automatic':True,'fast':True}}

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.profiles=Profiles(ROOT,self.folder.name)
        self.one=self.prepare('one','15');self.two=self.prepare('two','16')
    def prepare(self,name,index):
        p=self.profiles;p.save_settings(name,draft(index));w=p.get(name)
        w.state.update(resolved_instance=index,resolved_home='F:/MuMu',resolved_created=123456+int(index))
        w.start=Mock();return w
    def start(self,names=('one','two'),request='a'*32):return self.profiles.batch_start(list(names),request)
    def test_uses_each_saved_config_without_cross_copying(self):
        second=draft('16','3.7','6:30');second['points']=[[1,2],[1.1,2.1]];second['flags']['automatic']=False
        self.profiles.save_settings('two',second)
        first_before=copy.deepcopy(self.one.state);second_before=copy.deepcopy(self.two.state)
        result=self.start();self.assertTrue(result['accepted'])
        one=self.one.start.call_args;two=self.two.start.call_args
        self.assertEqual(one.args[0]['km'],2.1);self.assertEqual(two.args[0]['km'],3.7)
        self.assertEqual(one.args[0]['pace_seconds'],250);self.assertEqual(two.args[0]['pace_seconds'],390)
        self.assertEqual(two.args[0]['points'],second['points']);self.assertFalse(two.args[0]['automatic'])
        self.assertTrue(one.kwargs['new']);self.assertTrue(two.kwargs['new'])
        self.assertEqual(self.one.state,first_before);self.assertEqual(self.two.state,second_before)
    def test_auto_selector_preserves_binding_identity_check(self):
        self.profiles.save_settings('one',draft(''))
        self.start(['one']);self.assertEqual(self.one.start.call_args.args[0]['instance'],'')
        self.assertEqual(self.one.state['resolved_instance'],'15')
    def test_conflicting_instances_abort_entire_selection(self):
        self.profiles.save_settings('two',draft('015'))
        result=self.start();self.assertFalse(result['accepted'])
        self.assertTrue(all('冲突' in r['message'] for r in result['results']))
        self.one.start.assert_not_called();self.two.start.assert_not_called()
    def test_any_invalid_saved_config_starts_nothing(self):
        broken=draft('16');broken['values']['pace']='6:';self.profiles.save_settings('two',broken)
        result=self.start();self.assertFalse(result['accepted'])
        self.assertEqual([r['status'] for r in result['results']],['not_started','invalid'])
        self.one.start.assert_not_called();self.two.start.assert_not_called()
    def test_busy_profile_skipped_without_changing_current_job(self):
        self.one.busy=True;self.one.state.update(job='b'*32,phase='simulation',config={'instance':'15','mumu_home':'F:/MuMu'})
        before=copy.deepcopy(self.one.state);result=self.start()
        self.assertEqual(result['results'][0]['status'],'skipped_running');self.one.start.assert_not_called();self.two.start.assert_called_once()
        self.assertEqual(self.one.state,before)
    def test_running_unselected_profile_reserves_its_instance(self):
        other=self.prepare('other','15');other.busy=True;other.state['config']={'instance':'15','mumu_home':'F:/MuMu'}
        self.assertFalse(self.start(['one'])['accepted']);self.one.start.assert_not_called()
    def test_unbound_profile_rejected_instead_of_creating_vm(self):
        self.profiles.save_settings('one',draft(''));self.one.state.pop('resolved_instance')
        self.assertFalse(self.start(['one'])['accepted']);self.one.start.assert_not_called()
    def test_unfinished_job_and_stale_bridges_require_manual_handling(self):
        self.one.state.update(phase='paused',job='c'*32)
        self.assertFalse(self.start(['one'])['accepted'])
        self.one.state.update(phase='failed',bridges_started=['relay'])
        self.assertFalse(self.start(['one'])['accepted']);self.one.start.assert_not_called()
    def test_completed_job_starts_new_once(self):
        self.one.state.update(phase='complete',job='c'*32)
        self.start(['one']);self.assertTrue(self.one.start.call_args.kwargs['new'])
    def test_missing_saved_draft_or_incomplete_numeric_data_rejected(self):
        self.prepare('empty','17');self.profiles.get('empty').data_dir.joinpath('settings.json').write_text(json.dumps({'schema':1,'draft':None}),encoding='utf8')
        self.assertFalse(self.start(['empty'])['accepted'])
        for field,value in [('km',''),('km','nan'),('loop','wrong'),('direction','2.5')]:
            d=draft();d['values'][field]=value
            with self.assertRaises(ValueError):saved_configuration(d)
    def test_repeat_request_and_concurrent_repeat_never_dispatch_twice(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.start(),range(2)))
        self.assertEqual(results[0],results[1]);self.one.start.assert_called_once();self.two.start.assert_called_once()
        self.assertEqual(self.start(),results[0]);self.one.start.assert_called_once()
    def test_restart_recovers_request_without_resending(self):
        first=self.start();restored=Profiles(ROOT,self.folder.name)
        for name in ['one','two']:restored.get(name).start=Mock()
        self.assertEqual(restored.batch_start(['one','two'],'a'*32),first)
        restored.get('one').start.assert_not_called();restored.get('two').start.assert_not_called()
    def test_interrupted_dispatch_reports_uncertainty_and_does_not_resend(self):
        path=Path(self.folder.name)/'batch-start.json'
        path.write_text(json.dumps({'a'*32:{'profiles':['one'],'accepted':True,'results':[{'name':'one','status':'dispatching','message':'uncertain'}]}}),encoding='utf8')
        result=self.start(['one']);self.assertEqual(result['results'][0]['status'],'dispatching');self.one.start.assert_not_called()
    def test_corrupt_journal_does_not_guess_or_start(self):
        Path(self.folder.name,'batch-start.json').write_text('not json',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'避免重复'):self.start()
        self.one.start.assert_not_called()
    def test_partial_dispatch_failure_visible_and_never_retried(self):
        self.one.start.side_effect=RuntimeError('fixture failure');result=self.start()
        self.assertEqual([r['status'] for r in result['results']],['failed','started']);self.start();self.one.start.assert_called_once();self.two.start.assert_called_once()
    def test_unknown_duplicate_or_invalid_ids_do_not_create_profiles(self):
        for names,request in [(['missing'],'a'*32),(['one','ONE'],'a'*32),([], 'a'*32),(['one'],'bad')]:
            with self.assertRaises(ValueError):self.profiles.batch_start(names,request)
        self.assertNotIn('missing',self.profiles.names());self.one.start.assert_not_called()
        self.start(['one'])
        with self.assertRaises(ValueError):self.start(['two'])
    def test_http_contract_auth_and_saved_config_dispatch(self):
        server=make_server(ROOT,self.folder.name);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(thread.join,3);self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        for name in ['one','two']:server.profiles.get(name).start=Mock()
        base='http://127.0.0.1:'+str(server.server_port)
        payload=json.dumps({'profiles':['one','two'],'request_id':'d'*32}).encode()
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with self.assertRaises(urllib.error.HTTPError) as denied:opener.open(urllib.request.Request(base+'/api/batch-start',data=payload))
        self.assertEqual(denied.exception.code,403)
        req=urllib.request.Request(base+'/api/batch-start',data=payload,headers={'Authorization':'Bearer '+server.token,'Content-Type':'application/json'})
        with opener.open(req) as response:reply=json.load(response)
        self.assertTrue(reply['accepted']);self.assertEqual(len(reply['results']),2)
        with opener.open(req) as response:self.assertEqual(json.load(response),reply)
        server.profiles.get('one').start.assert_called_once();server.profiles.get('two').start.assert_called_once()

if __name__=='__main__':unittest.main(verbosity=2)

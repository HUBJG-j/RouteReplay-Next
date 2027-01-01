from pathlib import Path
import copy,json,sys,tempfile,threading,unittest,urllib.request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'desktop'))
from profiles import Profiles,validate_draft
from server import make_server


def draft():
    return {'points':[[30.5145,114.4014]],
            'values':{'km':'3.5','pace':'6:15','instance':'11','mumu_home':'F:/MuMu','preset':'west'},
            'flags':{'automatic':True,'orientation':False}}


class ProfilePersistenceTests(unittest.TestCase):
    def test_created_profile_survives_without_starting_any_task(self):
        with tempfile.TemporaryDirectory() as folder:
            profiles=Profiles(ROOT,folder)
            profiles.get('account2')
            (Path(folder)/'profiles/legacy_empty').mkdir()
            (Path(folder)/'profiles'/'default').mkdir()
            restored=Profiles(ROOT,folder)
            self.assertEqual(restored.names(),['account2','legacy_empty'])
            with self.assertRaisesRegex(ValueError,'default'): restored.get('default')
            self.assertEqual(restored.get('account2').state['phase'],'idle')

    def test_edited_and_unfinished_values_restore_independently(self):
        with tempfile.TemporaryDirectory() as folder:
            profiles=Profiles(ROOT,folder)
            first=draft();second=draft();second['points']=[];second['values'].update(pace='6:',km='',instance='2')
            profiles.save_settings('one',first);profiles.save_settings('two',second)
            restored=Profiles(ROOT,folder)
            self.assertEqual(restored.settings('one')['draft'],first)
            self.assertEqual(restored.settings('two')['draft'],second)
            self.assertFalse((Path(folder)/'profiles/one/workflow.json').exists())

    def test_saving_parameters_does_not_change_running_job(self):
        with tempfile.TemporaryDirectory() as folder:
            profiles=Profiles(ROOT,folder);workflow=profiles.get('one')
            workflow.state.update(phase='simulation',job='a'*32,config={'km':3,'instance':'6'})
            previous=copy.deepcopy(workflow.state)
            profiles.save_settings('one',draft())
            self.assertEqual(workflow.state,previous)

    def test_invalid_or_extra_fields_cannot_overwrite_saved_draft(self):
        with tempfile.TemporaryDirectory() as folder:
            profiles=Profiles(ROOT,folder);good=draft();profiles.save_settings('one',good)
            for value in ({**good,'password':'secret'}, {**good,'points':[[True,114]]},
                          {**good,'values':{**good['values'],'password':'secret'}},
                          {**good,'flags':{'automatic':'true'}}, {**good,'points':[[float('nan'),0]]}):
                with self.assertRaises(ValueError):profiles.save_settings('one',value)
            self.assertEqual(profiles.settings('one')['draft'],good)
            self.assertNotIn('password',(Path(folder)/'profiles/one/settings.json').read_text('utf8'))

    def test_http_list_save_and_offline_bootstrap(self):
        with tempfile.TemporaryDirectory() as folder:
            server=make_server(ROOT,folder)
            workflow=server.profiles.get('one')
            def offline(*args,**kwargs):raise RuntimeError('MuMu not installed')
            workflow.discover=offline
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            base='http://127.0.0.1:'+str(server.server_port)
            headers={'Authorization':'Bearer '+server.token,'Content-Type':'application/json'}
            def request(path,data=None):
                with urllib.request.urlopen(urllib.request.Request(base+path,headers=headers,data=None if data is None else json.dumps(data).encode())) as response:
                    return json.load(response)
            try:
                request('/api/settings?profile=one',draft())
                self.assertEqual(request('/api/profiles?profile=two')['profiles'],['one','two'])
                result=request('/api/bootstrap?profile=one')
                self.assertEqual(result['settings']['draft'],draft())
                self.assertEqual(result['profiles'],['one','two'])
                self.assertIn('not installed',result['environment_error'])
                self.assertTrue(result['presets'])
            finally:
                server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()

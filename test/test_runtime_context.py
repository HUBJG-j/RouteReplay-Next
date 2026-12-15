"""Desktop launches must not silently reuse a restricted agent backend."""
import json
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'desktop'))
import launch
from core import Workflow
from runtime_context import require_desktop_context


class RuntimeContextTests(unittest.TestCase):
    def test_portable_launcher_imports_its_siblings_in_isolated_python(self):
        launcher=Path(__file__).resolve().parents[1]/'desktop/launch.py'
        with tempfile.TemporaryDirectory() as folder:
            result=subprocess.run([sys.executable,'-I','-B',str(launcher),'--help'],
                cwd=folder,capture_output=True,encoding='utf8',errors='replace',timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('--state-dir',result.stdout)

    def test_restricted_backend_fails_before_any_vm_or_login_action(self):
        with tempfile.TemporaryDirectory() as folder:
            workflow=Workflow(folder,folder)
            workflow.discover=Mock(side_effect=AssertionError('Must not start MuMu'))
            with patch('runtime_context.runtime_context',return_value={'restricted':True}):
                workflow.execute()
            self.assertEqual(workflow.state['phase'],'failed')
            self.assertIn('受限',workflow.state['message'])
            workflow.discover.assert_not_called()

    def test_desktop_context_is_accepted_without_elevation(self):
        with patch('runtime_context.runtime_context',return_value={'restricted':False}):
            require_desktop_context()

    def test_desktop_launcher_replaces_idle_restricted_host(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);record=root/'host.json'
            record.write_text(json.dumps({'port':12345,'url':'http://127.0.0.1:12345/#local','token':'local'}),'utf8')
            ping=Mock();ping.__enter__=Mock(return_value=ping);ping.__exit__=Mock(return_value=False)
            quit_reply=Mock();quit_reply.__enter__=Mock(return_value=quit_reply);quit_reply.__exit__=Mock(return_value=False)
            requests=[]
            def open_request(request,**kwargs):
                requests.append(request)
                if request.full_url.endswith('/api/quit'):
                    record.unlink()
                    return quit_reply
                return ping
            with patch.object(launch.LOCAL_HTTP,'open',side_effect=open_request), \
                 patch('launch.runtime_context',return_value={'restricted':False}), \
                 patch('launch.json.load',side_effect=[{'version':launch.VERSION,'root':str(root),'runtime_context':{'restricted':True}},{}]):
                self.assertIsNone(launch.existing(record,root))
            self.assertEqual([request.get_method() for request in requests],['GET','POST'])
            self.assertTrue(requests[-1].full_url.endswith('/api/quit'))

    def test_busy_backend_rejection_is_not_overridden(self):
        import urllib.error
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);record=root/'host.json'
            record.write_text(json.dumps({'port':12345,'url':'http://127.0.0.1:12345/#local','token':'local'}),'utf8')
            response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
            with patch.object(launch.LOCAL_HTTP,'open',side_effect=[response,urllib.error.HTTPError('local',409,'Busy',{},None)]), \
                 patch('launch.runtime_context',return_value={'restricted':False}), \
                 patch('launch.json.load',return_value={'version':launch.VERSION,'root':str(root),'runtime_context':{'restricted':True}}):
                with self.assertRaises(urllib.error.HTTPError):launch.existing(record,root)
            self.assertTrue(record.exists())

if __name__=='__main__':unittest.main()

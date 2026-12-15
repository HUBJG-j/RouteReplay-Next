from pathlib import Path
import sys,tempfile,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'desktop'))
import launch

class AppWindowLaunchTests(unittest.TestCase):
    def test_open_browser_uses_app_window_with_dedicated_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            executable=Path(folder)/'chrome.exe';executable.write_bytes(b'')
            calls=[]
            def fake_popen(arguments,**kwargs):
                calls.append(arguments)
                class P: pass
                return P()
            with patch.object(launch,'browser_executables',return_value=iter([executable])), patch.object(launch.subprocess,'Popen',side_effect=fake_popen):
                ok=launch.open_browser('http://127.0.0.1:1234/#tok',Path(folder)/'state')
            self.assertTrue(ok)
            self.assertEqual(len(calls),1)
            args=calls[0]
            self.assertEqual(args[0],str(executable))
            self.assertIn('--app=http://127.0.0.1:1234/#tok',args)
            profile=str(Path(folder)/'state'/'app-window-profile')
            self.assertIn('--user-data-dir='+profile,args)
            self.assertTrue(Path(profile).is_dir())


class PythonwBridgeTests(unittest.TestCase):
    def test_console_python_prefers_sibling_python_exe(self):
        with tempfile.TemporaryDirectory() as folder:
            py=Path(folder)/'python.exe';py.write_bytes(b'')
            pw=Path(folder)/'pythonw.exe';pw.write_bytes(b'')
            with patch.object(launch.sys,'executable',str(pw)):
                self.assertEqual(launch.console_python(),str(py))
    def test_bridge_environment_uses_console_python(self):
        import core
        with tempfile.TemporaryDirectory() as folder:
            py=Path(folder)/'python.exe';py.write_bytes(b'')
            pw=Path(folder)/'pythonw.exe';pw.write_bytes(b'')
            with patch.object(core.sys,'executable',str(pw)):
                env=core.command_environment('powershell.exe')
            self.assertEqual(env['ROUTE_PYTHON'],str(py))

if __name__=='__main__':unittest.main()

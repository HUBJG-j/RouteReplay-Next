"""Manual latest-version replay must not attach to the sports process."""
from pathlib import Path
import subprocess,sys,tempfile,unittest
from unittest.mock import Mock,patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'desktop'),str(ROOT/'mumu'),str(ROOT/'test')]
from core import Workflow,validated,OWN
from test_desktop import settings

class Iteration0810Tests(unittest.TestCase):
 def test_manual_latest_uses_gnss_without_a_sports_process_helper(self):
  for version,abi,expected,fail_helper in [('1.2.1','arm64-v8a',['relay'],False),('1.1.0','armeabi-v7a',['relay','helper'],False),('1.2.1','arm64-v8a',['relay','helper'],True)]:
   with self.subTest(version=version,fail_helper=fail_helper),tempfile.TemporaryDirectory() as folder:
    w=Workflow(ROOT,folder);cfg=settings();cfg.update(sports_version=version,automatic=fail_helper,instance='14')
    w.state.update(job='c'*32,config=validated(cfg));w.home=str(ROOT)
    w.discover=lambda *_:True;w.ensure_manager=lambda:None;w.package=lambda _:True
    device={'index':'14','android_version':'12.0','created_timestamp':123,'is_process_started':True,
            'is_android_started':True,'adb_host_ip':'127.0.0.1','adb_port':16832}
    def cli(*args,**kwargs):
     if args==('version',):return {'version':'6.8.21'}
     if args==('main','engine','state'):return {'return':{'12':{'installed':True}}}
     if args==('info','--vmindex','all'):return {'14':device}
     if args==('info','--vmindex','14'):return device
     self.fail('Unexpected VM mutation: '+repr(args))
    w.cli=cli;w.ps=lambda *_args,**_kwargs:''
    w.ensure_location_ready=lambda:{'coarse':True,'fine':True,'system_location':True}
    commands=[]
    def adb(*args,**kwargs):
     commands.append(args)
     if args==('shell','dumpsys','user'):text='  State: RUNNING_UNLOCKED\n'
     else:text='versionCode=11' if args[-1]==OWN else 'versionCode=11\nversionName='+version+'\nprimaryCpuAbi='+abi
     return subprocess.CompletedProcess(args,0,text,'')
    w.adb=adb;w.remote=lambda:{'job':'','state':'idle'}
    bridges=[];exits=[]
    def start_bridge(name,script):
     bridges.append(name)
     if fail_helper and name=='helper':raise RuntimeError('fixture helper attach failed')
    w.start_bridge=start_bridge
    w.monitor=lambda:w.state.update(phase='complete');w.exit_mumu=lambda:exits.append(True)
    xml='<hierarchy><node package="net.crigh.hzkjsport" text="开始锻炼" enabled="true" clickable="true" bounds="[0,0][100,50]"/></hierarchy>'
    with patch('core.require_desktop_context'), patch('core.run',return_value=subprocess.CompletedProcess([],0,'','')), \
         patch('startup_compat12.prepare_startup',return_value={'changed':False}), \
         patch('automation.AdbUI',return_value=Mock()),patch('startup.wait_readable_startup',return_value=xml):
     w.execute()
    self.assertEqual(w.state['phase'],'failed' if fail_helper else 'complete',w.state['message'])
    self.assertEqual(bridges,expected)
    if fail_helper:
     self.assertFalse(exits)
     self.assertFalse(w.state.get('start_command_sent'))
     self.assertFalse(any(OWN+'/.DesktopActivity' in command for command in commands))

if __name__=='__main__':unittest.main()

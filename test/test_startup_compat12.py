"""Wrong-device refusal and root restoration for the new Android 12 adapter."""
from pathlib import Path
import json,subprocess,sys,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'mumu'))
import startup_compat12 as c

def info():
 return {'index':'14','created_timestamp':1796488633545257,'android_version':'12.0',
         'is_android_started':True,'adb_host_ip':'127.0.0.1','adb_port':16832}

class StartupCompat12Tests(unittest.TestCase):
 def test_replaced_instance_or_remote_endpoint_is_rejected(self):
  for field,value in [('index','11'),('created_timestamp',1),('android_version','15.0'),
                      ('adb_host_ip','192.0.2.1'),('adb_port',-1),('is_android_started',False)]:
   row=info();row[field]=value
   with self.subTest(field=field),self.assertRaises(RuntimeError):c.validate_instance(row,'14',info()['created_timestamp'])

 def test_unknown_translator_never_attempts_root(self):
  calls=[]
  def adb(*args,**kwargs):
   calls.append(args)
   text='12' if args==('shell','getprop ro.build.version.release') else 'unknown  /system/lib64/libhoudini.so'
   return subprocess.CompletedProcess(args,0,text,'')
  with self.assertRaisesRegex(RuntimeError,'转译器'):c.prepare_startup('14',info()['created_timestamp'],info,adb)
  self.assertFalse(any(x[0]=='root' for x in calls))

 def test_live_application_is_preserved_before_first_adaptation(self):
  m=json.loads(c.MANIFEST.read_text('utf8'));calls=[]
  def adb(*args,**kwargs):
   calls.append(args);command=args[-1]
   text={'getprop ro.build.version.release':'12','sha256sum /system/lib64/libhoudini.so':m['translator_sha256'],
         'sha256sum '+c.TARGET:m['native_bridge_sha256'],'pidof '+c.PACKAGE:'1234'}[command]
   return subprocess.CompletedProcess(args,0,text,'')
  with self.assertRaisesRegex(RuntimeError,'先关闭'):c.prepare_startup('14',info()['created_timestamp'],info,adb)
  self.assertFalse(any(x[0]=='root' or 'ctl.' in str(x) for x in calls))

 def test_push_failure_restores_normal_shell_and_never_stops_framework(self):
  m=json.loads(c.MANIFEST.read_text('utf8'));calls=[];root=False
  def adb(*args,**kwargs):
   nonlocal root
   calls.append(args)
   if args[0]=='root':root=True;return subprocess.CompletedProcess(args,0,'','')
   if args[0]=='unroot':root=False;return subprocess.CompletedProcess(args,0,'','')
   if args[0]=='push':raise RuntimeError('transfer failed')
   command=args[-1]
   text={'getprop ro.build.version.release':'12','sha256sum /system/lib64/libhoudini.so':m['translator_sha256'],
         'sha256sum '+c.TARGET:m['native_bridge_sha256'],'pidof '+c.PACKAGE:'',
         'cat /proc/sys/kernel/random/boot_id':'test-boot','getenforce':'Permissive',
         'stat -c %u:%g:%a /data/local':'0:0:751','id':'uid=0(root)' if root else 'uid=2000(shell)'}.get(command,'')
   return subprocess.CompletedProcess(args,0,text,'')
  with self.assertRaisesRegex(RuntimeError,'transfer failed'):c.prepare_startup('14',info()['created_timestamp'],info,adb)
  self.assertFalse(root);self.assertIn(('unroot',),calls)
  self.assertFalse(any('ctl.' in str(x) for x in calls))

 def test_root_command_timeout_still_checks_reconnected_uid_and_restores_shell(self):
  m=json.loads(c.MANIFEST.read_text('utf8'));calls=[];root=False;reads=0
  def adb(*args,**kwargs):
   nonlocal root,reads
   calls.append(args)
   if args[0]=='root':
    root=True;raise subprocess.TimeoutExpired('adb root',15)
   if args[0]=='unroot':root=False;return subprocess.CompletedProcess(args,0,'','')
   command=args[-1]
   if command=='cat /proc/123/maps':
    reads+=1
    if reads==1:raise RuntimeError('Permission denied')
    text=c.STAGE+'/libnb.original.so'
   else:text={'getprop ro.build.version.release':'12','sha256sum /system/lib64/libhoudini.so':m['translator_sha256'],
              'sha256sum '+c.TARGET:c.SHIM_SHA,'pidof zygote64':'123','id':'uid=0(root)' if root else 'uid=2000(shell)',
              'dumpsys connectivity':'Active default network: 100'}.get(command,'')
   return subprocess.CompletedProcess(args,0,text,'')
  with patch.object(c.time,'sleep'):
   result=c.prepare_startup('14',info()['created_timestamp'],info,adb)
  self.assertFalse(result['changed']);self.assertFalse(root)
  self.assertIn(('connect','127.0.0.1:16832'),calls)
  self.assertIn(('unroot',),calls)

 def test_framework_transient_disconnect_recovers_but_a_new_boot_is_rejected(self):
  m=json.loads(c.MANIFEST.read_text('utf8'))
  for reboot in (False,True):
   with self.subTest(reboot=reboot):
    root=False;mounted=False;started=False;dropped=False;rebooted=False;native_state='running';calls=[]
    def adb(*args,**kwargs):
     nonlocal root,mounted,started,dropped,rebooted,native_state
     calls.append(args)
     if args[0] in ('root','unroot'):
      root=args[0]=='root';return subprocess.CompletedProcess(args,0,'','')
     command=args[-1]
     if 'mount --bind' in command:mounted=True
     if 'umount '+c.TARGET in command:mounted=False
     if command.startswith('setprop ctl.start zygote;'):started=True
     if command.startswith('setprop ctl.stop netd;'):native_state='stopped'
     if command.startswith('setprop ctl.start netd;'):native_state='running'
     if command=='cat /proc/sys/kernel/random/boot_id' and started and not dropped:
      dropped=True;raise RuntimeError('error: closed')
     if command=='cat /proc/sys/kernel/random/boot_id' and started and reboot:
      rebooted=True
     text={'getprop ro.build.version.release':'12','sha256sum /system/lib64/libhoudini.so':m['translator_sha256'],
           'sha256sum '+c.TARGET:c.SHIM_SHA if mounted else m['native_bridge_sha256'],
           'sha256sum '+c.STAGE+'/libnb.original.so':m['native_bridge_sha256'],
           'sha256sum '+c.STAGE+'/libmumucompat.so':c.SHIM_SHA,
           'pidof '+c.PACKAGE:'','cat /proc/sys/kernel/random/boot_id':'new-boot' if rebooted else 'boot',
           'id':'uid=0(root)' if root else 'uid=2000(shell)','getenforce':'Permissive',
           'stat -c %u:%g:%a /data/local':'0:0:751','getprop init.svc.zygote; getprop init.svc.zygote_secondary':'stopped\nstopped',
           'service check package':'Service package: found','service check activity':'Service activity: found','pidof zygote64':'123',
           'getprop init.svc.netd; getprop init.svc.wificond':native_state+'\n'+native_state,
           'dumpsys connectivity':'Active default network: 100',
           'cat /proc/123/maps':c.STAGE+'/libnb.original.so'}.get(command,'')
     return subprocess.CompletedProcess(args,0,text,'')
    with patch.object(c.time,'sleep'):
     if reboot:
      with self.assertRaisesRegex(RuntimeError,'整机重启'):c.prepare_startup('14',info()['created_timestamp'],info,adb)
      self.assertFalse(mounted)
     else:self.assertTrue(c.prepare_startup('14',info()['created_timestamp'],info,adb)['changed'])
    self.assertTrue(dropped);self.assertFalse(root)
    commands=[x[-1] for x in calls if x[0]=='shell']
    self.assertLess(commands.index('setprop ctl.stop netd; setprop ctl.stop wificond'),commands.index('setprop ctl.start zygote; setprop ctl.start zygote_secondary'))
    self.assertLess(commands.index('setprop ctl.start netd; setprop ctl.start wificond'),commands.index('setprop ctl.start zygote; setprop ctl.start zygote_secondary'))

 def test_existing_adapter_with_no_default_network_does_not_restart_an_application(self):
  m=json.loads(c.MANIFEST.read_text('utf8'));calls=[]
  def adb(*args,**kwargs):
   calls.append(args)
   text={'getprop ro.build.version.release':'12','sha256sum /system/lib64/libhoudini.so':m['translator_sha256'],
         'sha256sum '+c.TARGET:c.SHIM_SHA,'pidof zygote64':'123',
         'cat /proc/123/maps':c.STAGE+'/libnb.original.so','dumpsys connectivity':'Active default network: none'}.get(args[-1],'')
   return subprocess.CompletedProcess(args,0,text,'')
  with self.assertRaisesRegex(RuntimeError,'默认网络未恢复'):c.prepare_startup('14',info()['created_timestamp'],info,adb)
  self.assertFalse(any('ctl.' in str(x) or x[0] in ('root','unroot') for x in calls))


 def test_framework_recovery_waits_for_zygote_and_activity_before_maps(self):
  m=json.loads(c.MANIFEST.read_text('utf8'));calls=[];root=False;mounted=False;started=False;native_state='running';zygote_polls=0
  def adb(*args,**kwargs):
   nonlocal root,mounted,started,native_state,zygote_polls
   calls.append(args)
   if args[0]=='root':
    root=True;return subprocess.CompletedProcess(args,0,'','')
   if args[0]=='unroot':
    root=False;return subprocess.CompletedProcess(args,0,'','')
   if args[0]=='push':return subprocess.CompletedProcess(args,0,'','')
   command=args[-1]
   if 'mount --bind' in command:mounted=True
   if 'umount '+c.TARGET in command:mounted=False
   if command.startswith('setprop ctl.start zygote;'):started=True;zygote_polls=0
   if command.startswith('setprop ctl.stop netd;'):native_state='stopped'
   if command.startswith('setprop ctl.start netd;'):native_state='running'
   if command=='pidof zygote64':
    zygote_polls+=1;text='123' if started and zygote_polls>=3 else ''
   elif command=='service check activity':text='Service activity: found' if zygote_polls>=2 else ''
   else:text={'getprop ro.build.version.release':'12','sha256sum /system/lib64/libhoudini.so':m['translator_sha256'],
         'sha256sum '+c.TARGET:c.SHIM_SHA if mounted else m['native_bridge_sha256'],
         'sha256sum '+c.STAGE+'/libnb.original.so':m['native_bridge_sha256'],
         'sha256sum '+c.STAGE+'/libmumucompat.so':c.SHIM_SHA,
         'pidof '+c.PACKAGE:'','cat /proc/sys/kernel/random/boot_id':'boot',
         'id':'uid=0(root)' if root else 'uid=2000(shell)','getenforce':'Permissive',
         'stat -c %u:%g:%a /data/local':'0:0:751','getprop init.svc.zygote; getprop init.svc.zygote_secondary':'stopped\nstopped',
         'service check package':'Service package: found','pidof zygote64':'123',
         'getprop init.svc.netd; getprop init.svc.wificond':native_state+'\n'+native_state,
         'dumpsys connectivity':'Active default network: 100',
         'cat /proc/123/maps':c.STAGE+'/libnb.original.so'}.get(command,'')
   return subprocess.CompletedProcess(args,0,text,'')
  with patch.object(c.time,'sleep'):
   result=c.prepare_startup('14',info()['created_timestamp'],info,adb)
  self.assertTrue(result['changed'])
  commands=[x[-1] for x in calls if x[0]=='shell']
  self.assertGreaterEqual(commands.count('service check activity'),4)
  self.assertGreaterEqual(commands.count('pidof zygote64'),4)
  self.assertFalse(root)

if __name__=='__main__':unittest.main()

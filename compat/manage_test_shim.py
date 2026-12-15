"""Test deployment/rollback controller, locked to the blank instance created in this task."""
from pathlib import Path
import subprocess,json,time,hashlib,argparse
import safety_common as safety
ROOT=Path(__file__).resolve().parent
CLI=safety.mumu_cli()
SERIAL=safety.SERIAL
DIRECTORY='/data/local/mumu-ptrace-stage'
TARGET='/system/lib64/libnb.so'
ORIGINAL='1afe50941171be61a7190eb99306c0a8eb95ac76023a10a3037317a5dafb683a'
H_ORIGINAL='b0132bc4c7c6351d6daecae51c19fb779408f0e34432310f13c48cb75c034f4d'
CANDIDATE=json.loads((ROOT/'final-candidate.json').read_text('utf8'))
APPROVED={CANDIDATE['sha256']}
parser=argparse.ArgumentParser()
parser.add_argument('action',choices=['apply','rollback','status'])
parser.add_argument('--expected-shim-sha')
parser.add_argument('--shim-file',type=Path)
parser.add_argument('--name',default='shim-deployment')
args=parser.parse_args()
def run(*parts,check=True,timeout=20):
 result=subprocess.run(list(map(str,parts)),capture_output=True,encoding='utf8',errors='replace',timeout=timeout,creationflags=0x08000000,env=safety.clean_env())
 if check and result.returncode:raise RuntimeError(result.stdout+result.stderr)
 return (result.stdout+result.stderr).strip()
def adb(*parts,**kwargs):return safety.run_adb(*parts,**kwargs)
def reconnect():
 safety.reconnect(timeout=8)
def digest(path):return adb('shell','sha256sum',path).split()[0]
transport=safety.preflight(require_verified=True)
info=json.loads(run(CLI,'info','--vmindex','7'))
assert info['created_timestamp']==1796441812482041 and info['android_version']=='15.0' and info['is_android_started']
assert info['adb_port']==16608
report={'action':args.action,'instance':info,'transport':transport,'initial_shell':adb('shell','id'),'phases':[]}
output=ROOT/(args.name+'.json')
def save():output.write_text(json.dumps(report,indent=2),'utf8')
def restart_framework():
 old=adb('shell','pidof','zygote64',check=False)
 report['phases'].append({'restart_from_zygote':old});save()
 print('Restarting Android framework in blank test instance 7',flush=True)
 report['restart_command']=adb('shell','setprop','ctl.restart','zygote',check=False)
 until=time.monotonic()+75
 while time.monotonic()<until:
  try:
   reconnect()
   now=adb('shell','pidof','zygote64',check=False,timeout=5)
   package=adb('shell','service','check','package',check=False,timeout=5)
  except (subprocess.TimeoutExpired,safety.SafetyError,OSError):
   time.sleep(.5)
   continue
  if now.isdigit() and now!=old and package.strip()=='Service package: found':
   report['phases'].append({'new_zygote':now,'package_service':package});save()
   return
  time.sleep(.5)
 raise RuntimeError('Framework restart did not become ready')
def rollback():
 assert not adb('shell','pidof','net.crigh.hzkjsport',check=False), 'Refusing to change runtime while target app is running'
 current=digest(TARGET)
 if current!=ORIGINAL:
  assert current in APPROVED, 'Refusing to remove an unknown bridge'
  unmount=adb('shell','nsenter','-t','1','-m','--','umount',TARGET,check=False)
  if 'Device or resource busy' in unmount:
   report['deferred_unmount']=True;save()
   adb('shell','nsenter','-t','1','-m','--','umount','-l',TARGET)
 assert digest(TARGET)==ORIGINAL
 restart_framework()
 report['rollback_hash']=digest(TARGET)
 assert digest('/system/lib64/libhoudini.so')==H_ORIGINAL
 report['rollback_mountinfo']=adb('shell',"cat /proc/1/mountinfo | grep ' /system/lib64/libnb.so '",check=False)
 assert not report['rollback_mountinfo'], 'Bridge mount remains after rollback'
 zygote=adb('shell','pidof','zygote64')
 maps=adb('shell','cat','/proc/'+zygote+'/maps')
 assert DIRECTORY+'/libnb.original.so' not in maps, 'Old bridge remains in new zygote'
 report['original_zygote_verified']=True
 # Only two exact files created by this controller; never recursively delete.
 if adb('shell',"test -d "+DIRECTORY+" && echo EXISTS",check=False)=='EXISTS':
  assert adb('shell',"test ! -L "+DIRECTORY+" && stat -c %u:%g:%a "+DIRECTORY)=='0:0:755'
  adb('shell','rm','-f',DIRECTORY+'/libnb.original.so',DIRECTORY+'/libmumucompat.so')
  report['stage_cleanup']=adb('shell','rmdir',DIRECTORY,check=False)
 report['rollback_log']=adb('logcat','-d','-v','threadtime','-s','MuMuPtraceCompat:I','libnb:I','AndroidRuntime:E','libc:F')
 save()
try:
 report['libnb_before']=digest(TARGET)
 report['houdini_before']=digest('/system/lib64/libhoudini.so')
 if args.action=='status':
  report['mountinfo']=adb('shell','cat /proc/1/mountinfo | grep -E "libnb.so|libhoudini.so"',check=False)
  save();print(json.dumps({k:v for k,v in report.items() if k not in ('log','rollback_log','zygote_maps','mountinfo')},indent=2));raise SystemExit(0)
 assert report['initial_shell'].startswith('uid=0')
 if args.action=='rollback':
  rollback();print(json.dumps({k:v for k,v in report.items() if k not in ('log','rollback_log','zygote_maps','mountinfo')},indent=2));raise SystemExit(0)
 assert args.expected_shim_sha and len(args.expected_shim_sha)==64
 assert args.expected_shim_sha==json.loads((ROOT/'final-candidate.json').read_text('utf8'))['sha256'], 'Only the final staged-path candidate may be applied'
 assert report['libnb_before']==ORIGINAL and report['houdini_before']==H_ORIGINAL
 shim=args.shim_file or ROOT/'shim/libmumucompat.so'
 assert hashlib.sha256(shim.read_bytes()).hexdigest()==args.expected_shim_sha
 assert not adb('shell','pidof','net.crigh.hzkjsport',check=False), 'Refusing to change runtime while target app is running'
 report['selinux']=adb('shell','getenforce')
 assert report['selinux']=='Permissive', 'Candidate was verified only on this factory permissive image'
 assert adb('shell','stat','-c','%u:%g:%a','/data/local')=='0:0:751'
 assert adb('shell',"test ! -L "+DIRECTORY+" && echo SAFE")=='SAFE'
 adb('shell','mkdir','-p',DIRECTORY)
 adb('shell','chown','0:0',DIRECTORY)
 adb('shell','chmod','755',DIRECTORY)
 assert adb('shell','stat','-c','%u:%g:%a',DIRECTORY)=='0:0:755'
 adb('shell','cp',TARGET,DIRECTORY+'/libnb.original.so')
 assert digest(DIRECTORY+'/libnb.original.so')==ORIGINAL
 adb('shell','chmod','644',DIRECTORY+'/libnb.original.so')
 adb('shell','chown','0:0',DIRECTORY+'/libnb.original.so')
 adb('shell','chcon','u:object_r:system_lib_file:s0',DIRECTORY+'/libnb.original.so')
 adb('push',shim,DIRECTORY+'/libmumucompat.so',timeout=30)
 assert digest(DIRECTORY+'/libmumucompat.so')==args.expected_shim_sha
 adb('shell','chmod','644',DIRECTORY+'/libmumucompat.so')
 adb('shell','chown','0:0',DIRECTORY+'/libmumucompat.so')
 adb('shell','chcon','u:object_r:system_lib_file:s0',DIRECTORY+'/libmumucompat.so')
 report['mount_attempted']=True;save()
 adb('shell','nsenter','-t','1','-m','--','mount','--bind',DIRECTORY+'/libmumucompat.so',TARGET)
 report['phases'].append({'temporary_driver_bind':digest(TARGET)});save()
 assert digest(TARGET)==args.expected_shim_sha
 restart_framework()
 zygote=adb('shell','pidof','zygote64').split()[0]
 report['zygote_maps']=adb('shell','cat /proc/'+zygote+'/maps | grep -E "libnb|libmumucompat"',check=False)
 report['log']=adb('logcat','-d','-v','threadtime','-s','MuMuPtraceCompat:I','libnb:I','AndroidRuntime:E','libc:F')
 report['libnb_after']=digest(TARGET)
 report['houdini_after']=digest('/system/lib64/libhoudini.so')
 assert report['houdini_after']==H_ORIGINAL
 report['framework_ready']=True
 save();print(json.dumps({k:v for k,v in report.items() if k not in ('log','rollback_log','zygote_maps','mountinfo')},indent=2))
except Exception as error:
 report['error']=str(error);save()
 if args.action=='apply' and report.get('mount_attempted'):
  try:
   reconnect()
   rollback()
  except Exception as recovery_error:report['recovery_error']=str(recovery_error);save()
 raise

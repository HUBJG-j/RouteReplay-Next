"""Verified-image Android 12 startup adapter; caller owns the selected VM lock.

No APK rewriting, account access, app launch or exercise actions. Temporary
mounts disappear on a full guest restart. Framework restart must use explicit
stop/start: ctl.restart zygote rebooted the stock MuMu 12 guest in our control.
"""
from pathlib import Path
import hashlib
import json
import re
import subprocess
import time

PROJECT=Path(__file__).resolve().parents[1]
MANIFEST=PROJECT/'compat/android12/manifest.json'
SHIM=PROJECT/'compat/android12/libmumucompat.so'
SHIM_SHA='c6a34b35bfa6e0c92f69030ff7e9a07498ecbea80cd568ee472812b251f92122'
TARGET='/system/lib64/libnb.so'
STAGE='/data/local/mumu-compat12'
PACKAGE='net.crigh.hzkjsport'
NATIVE_NETWORK_SERVICES=('netd','wificond')


def validate_instance(info,index,created):
    if (str(info.get('index'))!=str(index) or not isinstance(created,int) or created<=0
            or info.get('created_timestamp')!=created or info.get('android_version')!='12.0'
            or not info.get('is_android_started') or info.get('adb_host_ip')!='127.0.0.1'
            or not isinstance(info.get('adb_port'),int) or not 1024<=info['adb_port']<=65535):
        raise RuntimeError('Android 12 实例身份或本机 ADB 地址发生变化，已停止适配')


def prepare_startup(index,created,read_instance,adb,check=lambda:None,progress=lambda text:None):
    """Apply only to the exact selected instance, using its existing ADB transport."""
    manifest=json.loads(MANIFEST.read_text('utf8'))
    if not SHIM.is_file() or hashlib.sha256(SHIM.read_bytes()).hexdigest()!=SHIM_SHA:
        raise RuntimeError('Android 12 适配文件缺失或校验失败')
    first=read_instance();validate_instance(first,index,created)

    def guard():
        now=read_instance();validate_instance(now,index,created)
        if now['adb_port']!=first['adb_port']:
            raise RuntimeError('实例 ADB 端口发生变化，已停止适配')
    def shell(command,strict=True,timeout=12):
        result=adb('shell',command,check=strict,timeout=timeout)
        if strict and result.returncode:
            raise RuntimeError((result.stderr+result.stdout).strip())
        return result.stdout.strip()
    def digest(path):return shell('sha256sum '+path).split()[0]
    def maps():
        deadline=time.monotonic()+10
        while True:
            pids=[value for value in shell('pidof zygote64', strict=False).split() if value.isdigit()]
            if pids: return shell('cat /proc/'+pids[0]+'/maps')
            if time.monotonic()>=deadline:
                raise RuntimeError('Android 12 Zygote 尚未就绪')
            time.sleep(.2)
    def loaded():return STAGE+'/libnb.original.so' in maps()
    def network_ready():
        return bool(re.search(r'Active default network:\s+\d+',shell('dumpsys connectivity',strict=False,timeout=5)))
    def identity(root):
        # adbd closes its transport when changing UID. Some compatible ADB
        # clients wait for that old transport until their timeout expires.
        # Confirm the new connection and UID rather than trusting command exit.
        try:adb('root' if root else 'unroot',check=False,timeout=15)
        except subprocess.TimeoutExpired:pass
        until=time.monotonic()+35
        while time.monotonic()<until:
            try:
                adb('connect','127.0.0.1:'+str(first['adb_port']),check=False,timeout=4)
                value=shell('id',strict=False,timeout=4)
                if value.startswith('uid=0' if root else 'uid=2000'):return
            except (OSError,subprocess.SubprocessError,RuntimeError):pass
            time.sleep(.5)
        raise RuntimeError('ADB 未恢复到预期的 '+('root' if root else '普通 shell')+' 身份')
    if shell('getprop ro.build.version.release')!='12':
        raise RuntimeError('连接到的设备不是选定的 Android 12 实例')
    if digest('/system/lib64/libhoudini.so')!=manifest['translator_sha256']:
        raise RuntimeError('此 Android 12 转译器尚未验证，已停止适配')
    current=digest(TARGET)
    if current==SHIM_SHA:
        try:
            confirmed=loaded()
        except (RuntimeError,OSError,subprocess.SubprocessError):
            # Reading a root process's maps may require root even on a factory
            # permissive image. This check does not restart the framework/app.
            try:
                identity(True);guard();confirmed=loaded()
            finally:identity(False)
        if not confirmed:raise RuntimeError('适配层已挂载，但未能确认 Zygote 加载状态，请关闭应用后重试')
        if not network_ready():
            raise RuntimeError('启动适配已加载，但系统默认网络未恢复；请重启所选实例后重试，程序不会中断现有应用')
        return {'changed':False,'bridge_sha256':current}
    if current!=manifest['native_bridge_sha256']:
        raise RuntimeError('Android 12 原生桥接文件未知，已停止适配')
    if shell('pidof '+PACKAGE,strict=False):
        raise RuntimeError('请先关闭所选实例中的体育应用，再执行首次适配')
    check();guard()
    boot=shell('cat /proc/sys/kernel/random/boot_id')
    root_attempted=False;stopped=False;mounted=False;success=False

    def native_network(action,state):
        # Explicit stop/start avoids netd's onrestart -> zygote restart hook,
        # which causes a full MuMu guest reboot and clears temporary mounts.
        try:shell('; '.join('setprop ctl.'+action+' '+name for name in NATIVE_NETWORK_SERVICES),timeout=6)
        except (OSError,subprocess.SubprocessError,RuntimeError):pass
        until=time.monotonic()+35
        while time.monotonic()<until:
            try:
                adb('connect','127.0.0.1:'+str(first['adb_port']),check=False,timeout=4)
                states=shell('; '.join('getprop init.svc.'+name for name in NATIVE_NETWORK_SERVICES),timeout=4)
                if states.splitlines()==[state]*len(NATIVE_NETWORK_SERVICES):return
            except (OSError,subprocess.SubprocessError,RuntimeError):pass
            time.sleep(.3)
        raise RuntimeError('所选实例的网络服务未到达预期状态：'+state)
    def stop():
        shell('setprop ctl.stop zygote_secondary; setprop ctl.stop zygote')
        until=time.monotonic()+10
        while time.monotonic()<until:
            state=shell('getprop init.svc.zygote; getprop init.svc.zygote_secondary')
            if state.splitlines()==['stopped','stopped']:
                native_network('stop','stopped')
                # This is the storage cleanup performed by the image's normal
                # zygote onrestart hook. It leaves vold and user data intact.
                shell('vdc volume abort_fuse',timeout=8)
                return
            time.sleep(.2)
        raise RuntimeError('Android 框架停止未确认')
    def start():
        native_network('start','running')
        shell('setprop ctl.start zygote; setprop ctl.start zygote_secondary')
    def ready(require_network=True):
        until=time.monotonic()+90
        services_ready=False
        stable=0
        while time.monotonic()<until:
            try:
                adb('connect','127.0.0.1:'+str(first['adb_port']),check=False,timeout=4)
                observed_boot=shell('cat /proc/sys/kernel/random/boot_id',timeout=4)
                package=shell('service check package',strict=False,timeout=4)
                activity=shell('service check activity',strict=False,timeout=4)
                zygote=shell('pidof zygote64',strict=False,timeout=4)
            except (OSError,subprocess.SubprocessError,RuntimeError):
                stable=0;time.sleep(.5);continue
            if observed_boot!=boot:
                raise RuntimeError('Android 意外整机重启，临时适配未被确认')
            if package=='Service package: found' and activity=='Service activity: found' and zygote.strip():
                services_ready=True
                if require_network:
                    try: network_ok=network_ready()
                    except (OSError,subprocess.SubprocessError,RuntimeError): network_ok=False
                else: network_ok=True
                if network_ok:
                    # Two consecutive checks ensure the restarted zygote,
                    # package manager and activity manager have settled.
                    stable+=1
                    if stable>=2:return
                else: stable=0
            else:
                stable=0
            time.sleep(.5)
        if services_ready:raise RuntimeError('Android 包管理已就绪，但系统默认网络未恢复；未启动体育应用')
        raise RuntimeError('Android 包管理服务恢复超时')
    failure=None
    try:
        progress('正在准备 Android 12 原生兼容层；仅重启选定实例的框架')
        root_attempted=True;identity(True);check();guard()
        if shell('pidof '+PACKAGE,strict=False):raise RuntimeError('体育应用已启动，取消框架适配')
        if shell('getenforce')!='Permissive' or shell('stat -c %u:%g:%a /data/local')!='0:0:751':
            raise RuntimeError('Android 12 运行环境与已验证镜像不一致')
        shell('test ! -L '+STAGE+' && mkdir -p '+STAGE+' && chown 0:0 '+STAGE+' && chmod 755 '+STAGE)
        for name in ('libnb.original.so','libmumucompat.so'):shell('test ! -L '+STAGE+'/'+name)
        shell('cp '+TARGET+' '+STAGE+'/libnb.original.so')
        adb('push',str(SHIM),STAGE+'/libmumucompat.so',timeout=30)
        for name in ('libnb.original.so','libmumucompat.so'):
            path=STAGE+'/'+name
            shell('chown 0:0 '+path+' && chmod 644 '+path+' && chcon u:object_r:system_lib_file:s0 '+path)
        if digest(STAGE+'/libnb.original.so')!=manifest['native_bridge_sha256'] or digest(STAGE+'/libmumucompat.so')!=SHIM_SHA:
            raise RuntimeError('Android 12 兼容文件传输校验失败')
        check();guard();stopped=True;stop()
        shell('nsenter -t 1 -m -- mount --bind '+STAGE+'/libmumucompat.so '+TARGET);mounted=True
        start();ready();guard()
        if digest(TARGET)!=SHIM_SHA or not loaded():
            raise RuntimeError('框架恢复后未实际加载 Android 12 兼容层')
        success=True
    except BaseException as error:
        failure=error
    finally:
        cleanup=[]
        if stopped and not success:
            try:
                guard();identity(True);stop()
                if mounted:shell('nsenter -t 1 -m -- umount '+TARGET)
                start();ready(require_network=False)
                if digest(TARGET)!=manifest['native_bridge_sha256']:raise RuntimeError('原始桥接文件未恢复')
            except Exception as error:cleanup.append('框架恢复失败：'+str(error))
        if root_attempted:
            try:identity(False)
            except Exception as error:cleanup.append(str(error))
        if cleanup:
            raise RuntimeError(('适配失败：'+str(failure)+'；' if failure else '')+'；'.join(cleanup)) from failure
    if failure:raise failure
    return {'changed':True,'bridge_sha256':SHIM_SHA,'boot':boot}

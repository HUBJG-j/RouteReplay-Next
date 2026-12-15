"""Account-free startup diagnostics through the emulator's official ADB interface.

This module never injects code, changes device identity, clears app data, accepts
agreements, logs in, starts a workout or submits a record.
"""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'mumu'))
from automation import AdbUI, find_control, running_page, PACKAGE
from startup import wait_readable_startup, StartupError

FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)


def run(arguments, timeout=20):
    result=subprocess.run([str(a) for a in arguments],capture_output=True,timeout=timeout,creationflags=FLAGS)
    stdout=result.stdout.decode('utf8',errors='replace').strip()
    if result.returncode:
        raise RuntimeError('模拟器命令失败：'+result.stderr.decode('utf8',errors='replace')[-600:])
    return stdout


class ConsoleUI(AdbUI):
    def __init__(self, backend, home, instance):
        self.backend,self.home,self.instance=backend,Path(home),str(instance)
        if not re.fullmatch(r'\d{1,5}',self.instance):raise ValueError('实例编号无效')
        if backend=='mumu':
            cli=self.home/'nx_main/mumu-cli.exe'
            info=json.loads(run([cli,'info','--vmindex',self.instance]))
            if not info.get('is_android_started') or info.get('adb_host_ip')!='127.0.0.1':
                raise ValueError('请先启动所选 MuMu 实例并等待 Android 完成启动')
            adb=self.home/'nx_main/adb.exe';serial='127.0.0.1:'+str(info['adb_port'])
            run([adb,'connect',serial])
            super().__init__(adb,serial,lambda *a,timeout=10:run(a,timeout))
        else:
            self.console=self.home/('ldconsole.exe' if backend=='ldplayer' else 'NoxConsole.exe')
            if not self.console.is_file():raise ValueError('未找到所选模拟器的官方控制台')
            super().__init__('console','selected',None)

    def command(self,*args,timeout=10):
        if self.backend=='mumu':return super().command(*args,timeout=timeout)
        command=shlex.join(str(a) for a in args)
        if self.backend=='ldplayer':
            arguments=[self.console,'adb','--index',self.instance,'--command',command]
        else:
            arguments=[self.console,'adb','-index:'+self.instance,'-command:'+command]
        output=run(arguments,timeout)
        # Some vendor CLIs prefix an XML dump with their own status line.
        if args and args[0] in ('exec-out','shell') and '<hierarchy' in output:
            start=output.find('<?xml')
            output=output[start if start>=0 else output.find('<hierarchy'):]
        return output


def summarize_native_failure(log):
    return {
        'destroyed_mutex':log.count('pthread_mutex_lock called on a destroyed mutex'),
        'shell_library_mentioned':'libstub000.so' in log,
        'v5_native_registration_mentioned':'com.security.shell.V5App' in log,
        'self_exit_zero':bool(re.search(r'exited cleanly \(0\)',log)),
    }


def check_restart_safe(ui):
    """Do not force-stop a live app when the current workout state is unknown."""
    if not ui.pid():return
    snapshot=ui.snapshot()
    if PACKAGE not in snapshot:
        raise RuntimeError('原应用当前页面不可确认，未强制关闭；请先手动核对并退出应用')
    if running_page(snapshot) or find_control(snapshot,ids=(PACKAGE+':id/btn_finish',)):
        raise RuntimeError('检测到未结束的运动，已拒绝重启应用')


def probe(ui, cycles=1, relaunch=False, progress=print, clock=time.monotonic, sleep=time.sleep):
    if cycles<1 or cycles>5:raise ValueError('检测次数范围为 1–5')
    if cycles>1 and not relaunch:raise ValueError('多次检测需要显式选择允许重启应用')
    details=ui.command('shell','dumpsys','package',PACKAGE,timeout=20)
    match=re.search(r'versionName=([^\s]+)',details)
    if not match:raise ValueError('所选实例未安装体育应用；诊断工具不会覆盖安装或清空数据')
    identity={key:ui.command('shell','getprop',key).strip() for key in
              ('ro.build.version.release','ro.build.version.sdk','ro.product.cpu.abilist','ro.dalvik.vm.native.bridge')}
    report={'version':match[1],'device':identity,'cycles':[], 'scope':'startup only; no injection or account operation'}
    for attempt in range(1,cycles+1):
        if relaunch:
            check_restart_safe(ui)
            ui.command('shell','am','force-stop',PACKAGE)
        begin=clock()
        # Read the existing log without clearing other app diagnostics.
        ui.launch()
        try:
            wait_readable_startup(ui,lambda:None,progress,clock=clock,sleep=sleep,timeout=45,stable_seconds=8)
            pid=ui.pid()
            sleep(5)
            snapshot=ui.snapshot()
            stable=ui.pid()==pid and PACKAGE in snapshot
            row={'attempt':attempt,'stable':stable,'pid':pid,'duration_seconds':round(clock()-begin,2)}
            if not stable:row['error']='界面曾出现，但后续进程或页面未保持稳定'
        except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
            row={'attempt':attempt,'stable':False,'duration_seconds':round(clock()-begin,2),'error':str(exc)}
        log=ui.command('logcat','-d','-v','brief','-t','400',timeout=20)
        row['native_signals_last_400_lines']=summarize_native_failure(log)
        report['cycles'].append(row)
        progress(json.dumps(row,ensure_ascii=False))
        if not row['stable']:break
    report['requested_cycles_passed']=len(report['cycles'])==cycles and all(c['stable'] for c in report['cycles'])
    report['repeated_startup_passed']=cycles>=3 and report['requested_cycles_passed']
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend',choices=['mumu','ldplayer','nox'],required=True)
    parser.add_argument('--home',type=Path,required=True)
    parser.add_argument('--instance',required=True)
    parser.add_argument('--cycles',type=int,default=1)
    parser.add_argument('--relaunch',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    ui=ConsoleUI(args.backend,args.home,args.instance)
    try:
        report=probe(ui,args.cycles,args.relaunch,lambda text:print(text,flush=True))
        report.update(backend=args.backend,instance=args.instance)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        return 0 if report['requested_cycles_passed'] else 2
    finally:ui.close()


if __name__=='__main__':sys.exit(main())

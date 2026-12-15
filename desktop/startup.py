"""Read-only startup gate: a PID alone is not a usable application window."""
import subprocess
import time
from automation import FlowError, nodes


class StartupError(RuntimeError):
    pass


def wait_readable_startup(ui, check, progress, clock=time.monotonic, sleep=time.sleep, timeout=45, stable_seconds=5):
    deadline=clock()+timeout
    previous='';restarts=0;failures=0;seen=False;missing=0
    stable_pid='';stable_since=None;stable_reads=0
    while clock()<deadline:
        check()
        try:
            pid=ui.pid()
        except (OSError,subprocess.SubprocessError,RuntimeError) as exc:
            raise StartupError('无法读取体育应用进程；请检查模拟器与 ADB 连接，未开始桥接或模拟。') from exc
        if pid:
            seen=True;missing=0
            if previous and previous!=pid:
                restarts+=1
            previous=pid
            try:
                xml=ui.snapshot()
                tree,_parents=nodes(xml)
                usable=any(n.get('enabled')=='true' and n.get('visible-to-user')!='false'
                           and (n.get('clickable')=='true' or n.get('class','').endswith('EditText'))
                           and n.get('package') in ('net.crigh.hzkjsport','com.android.permissioncontroller','com.google.android.permissioncontroller')
                           for n in tree.iter('node'))
                if usable and ui.pid()==pid:
                    if stable_pid!=pid or stable_since is None:
                        stable_pid=pid;stable_since=clock();stable_reads=0
                    stable_reads+=1
                    if stable_reads>=3 and clock()-stable_since>=stable_seconds:
                        return xml
                    progress('已出现可交互界面，正在确认同一进程持续稳定…')
                else:
                    stable_pid='';stable_since=None;stable_reads=0
                failures=0
            except (OSError,subprocess.SubprocessError,RuntimeError):
                failures+=1
                stable_pid='';stable_since=None;stable_reads=0
        elif seen:
            missing+=1
            stable_pid='';stable_since=None;stable_reads=0
        progress('等待体育应用出现可交互界面；进程存在不算启动完成…')
        sleep(.75)
    if missing>=3:
        raise StartupError('华中大体育启动后已退出；未开始桥接或模拟，请检查原应用。')
    if restarts>=3:
        raise StartupError('华中大体育在等待期限内连续重启，未进入可用界面；未开始桥接或模拟。')
    if failures>=5:
        raise StartupError('华中大体育界面持续不可读取；未开始桥接或模拟，请检查原应用。')
    raise StartupError('华中大体育未在期限内出现可交互界面；未开始桥接或模拟。')

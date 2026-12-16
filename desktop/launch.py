"""Readable Windows entry point for the bundled local control panel."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import webbrowser
sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime_context import runtime_context

VERSION='1.0.1'
LOCAL_HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def console_python():
    # The desktop shortcut starts this launcher with pythonw.exe (no console).
    # PowerShell children (relay/helper bridges) must run under console python.exe;
    # otherwise PowerShell returns before them and reports a false relay failure.
    executable=Path(sys.executable)
    if executable.name.lower()=='pythonw.exe':
        sibling=executable.with_name('python.exe')
        if sibling.is_file():
            return str(sibling)
    return sys.executable


def _local_appdata():
    value=os.environ.get('LOCALAPPDATA')
    return Path(value) if value else (Path.home()/'AppData'/'Local')


def browser_executables():
    locations=[Path(os.environ.get('ProgramFiles','C:/Program Files')),
               Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)')),
               _local_appdata()]
    for base in locations:
        for relative in ('Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe'):
            executable=base/relative
            if executable.is_file():
                yield executable


def open_browser(url, state_dir=None):
    # Prefer a dedicated app-style window (no tabs/address bar) with its own
    # profile under the state directory, so the console feels like a standalone
    # desktop window and stays separate from the user's normal browser windows.
    profile=(Path(state_dir) if state_dir else _local_appdata()/'RouteReplay'/'desktop')/'app-window-profile'
    try:
        profile.mkdir(parents=True, exist_ok=True)
    except OSError:
        profile=None
    for executable in browser_executables():
        try:
            arguments=[str(executable),'--app='+url,'--no-first-run','--no-default-browser-check',
                       '--disable-features=Translate','--window-size=1440,1040']
            if profile is not None:
                arguments.append('--user-data-dir='+str(profile))
            subprocess.Popen(arguments,stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            return True
        except OSError:
            continue
    try:
        if webbrowser.open(url):
            return True
    except (NotImplementedError, OSError):
        pass
    # Some embedded Windows runtimes lack os.startfile. Use a local browser
    # executable directly, with an argument list and without a command shell.
    for executable in browser_executables():
        try:
            subprocess.Popen([str(executable),url],stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            return True
        except OSError:
            continue
    return False


def existing(record, root):
    try:
        value=json.loads(record.read_text('utf-8'))
        port=int(value['port'])
        if not 1<=port<=65535:
            return None
        origin='http://127.0.0.1:'+str(port)
        if value['url']!=origin+'/#'+value['token']:
            return None
        request=urllib.request.Request(origin+'/api/ping',headers={'Authorization':'Bearer '+value['token']})
        with LOCAL_HTTP.open(request,timeout=2) as response:
            reply=json.load(response)
    except (OSError,ValueError,KeyError,TypeError):
        return None
    if reply.get('version')!=VERSION or Path(reply.get('root','')).resolve()!=root:
        raise RuntimeError('Another version is running. Stop and exit the previous control panel first.')
    if reply.get('runtime_context',{}).get('restricted') and not runtime_context()['restricted']:
        # The desktop launch must not silently reuse an agent's restricted host.
        # /api/quit refuses while any profile or compatibility action is active.
        request=urllib.request.Request(origin+'/api/quit',data=b'{}',headers={
            'Authorization':'Bearer '+value['token'],'Content-Type':'application/json'})
        with LOCAL_HTTP.open(request,timeout=4) as response:
            json.load(response)
        deadline=time.monotonic()+5
        while record.exists() and time.monotonic()<deadline:
            time.sleep(.1)
        if record.exists():
            raise RuntimeError('受限控制台后台尚未退出；请停止任务并退出控制台后重新打开。')
        return None
    return value


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--state-dir',type=Path)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    data=args.state_dir or Path(os.environ['LOCALAPPDATA'])/'RouteReplay'/'desktop'
    data.mkdir(parents=True,exist_ok=True)
    record=data/'host.json'
    ready=existing(record,root)
    if ready is None:
        with (data/'host.err').open('wb') as errors:
            child=subprocess.Popen([console_python(),'-B',str(root/'desktop/server.py'),'--root',str(root),'--state-dir',str(data)],
                                   stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=errors,
                                   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if child.poll() is not None:
                raise RuntimeError('Local control panel did not start: '+(data/'host.err').read_text('utf-8',errors='replace'))
            ready=existing(record,root)
            if ready is not None:
                break
            time.sleep(.25)
        if ready is None:
            raise RuntimeError('Local control panel readiness timed out.')
    if args.no_browser:
        print(json.dumps({'ready':True,'version':VERSION,'port':ready['port']}))
    elif not open_browser(ready['url'], data):
        raise RuntimeError('The control panel window could not be opened.')


if __name__=='__main__':
    main()

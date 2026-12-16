import argparse, hashlib, json, os, re, shutil, subprocess, sys, zipfile
from pathlib import Path

REPO=Path(__file__).resolve().parents[1]
CSC=r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'

def copy_tree(src,dst,skip_dirs=()):
    src=Path(src); dst=Path(dst)
    for root,dirs,files in os.walk(src):
        dirs[:]=[d for d in dirs if d not in skip_dirs]
        rel=Path(root).relative_to(src)
        target=dst/rel
        target.mkdir(parents=True,exist_ok=True)
        for f in files:
            shutil.copy2(Path(root)/f, target/f)

def main():
    ap=argparse.ArgumentParser()
    default_runtime=os.environ.get('ROUTEREPLAY_RUNTIME') or str(REPO.parent/'RouteReplay-Next-Runtime'/'versions'/'0.9.0')
    ap.add_argument('--runtime',default=default_runtime)
    ap.add_argument('--version',default='1.0.0')
    ap.add_argument('--output',default=None)
    args=ap.parse_args()
    version=args.version; runtime=Path(args.runtime)
    if not (runtime/'runtime'/'python'/'python.exe').exists(): raise SystemExit('runtime directory invalid: '+str(runtime))
    dist=REPO/'dist'; dist.mkdir(exist_ok=True)
    staging=dist/f'package-{version}'
    if staging.exists(): shutil.rmtree(staging)
    vroot=staging/'versions'/version; vroot.mkdir(parents=True)
    print('copy runtime...',flush=True)
    copy_tree(runtime,vroot,skip_dirs=('__pycache__','verification','data'))
    # Overlay current source code and runtime scripts.
    for sub in ('desktop','mumu','examples'):
        if (REPO/sub).exists():
            if (vroot/sub).exists(): shutil.rmtree(vroot/sub)
            copy_tree(REPO/sub, vroot/sub, skip_dirs=('__pycache__',))
    if (REPO/'assets').exists():
        if (vroot/'assets').exists(): shutil.rmtree(vroot/'assets')
        copy_tree(REPO/'assets', vroot/'assets', skip_dirs=())
    for name in ('Start-HustGpsTest.ps1','Start-MuMuReplay.ps1','Host-Action.ps1','Launcher.ps1','MuMuDiscovery.ps1','MuMuHost.ps1','MuMuLifecycle.ps1','NativeProcess.ps1'):
        if (REPO/name).exists(): shutil.copy2(REPO/name, vroot/name)
    # Remove stale legacy docs/scripts from the version directory (keep binaries and verification).
    for p in list(vroot.iterdir()):
        if p.is_file() and (p.name.startswith('Release-') or p.name in {'Install.py','SHA256SUMS.txt','安装与使用.md','安装与使用.txt','先读我.txt','启动排障结果.md','旧版桥接修正.md','桥接与完整退出.md','第三方组件与来源.txt','验证结果.md','Start.cmd'}):
            p.unlink()
    for p in list(vroot.rglob('__pycache__')):
        if p.is_dir(): shutil.rmtree(p, ignore_errors=True)
    version_start=('@echo off\r\nsetlocal\r\nset "PYTHONUTF8=1"\r\ncd /d "%~dp0"\r\n"%~dp0runtime\\python\\python.exe" -B "%~dp0desktop\\launch.py" --state-dir "%~dp0..\\..\\data"\r\nif errorlevel 1 pause\r\n')
    (vroot/'Start.cmd').write_text(version_start,encoding='utf-8')
    # Update distribution metadata
    distj=vroot/'distribution.json'
    if distj.exists():
        try:
            d=json.loads(distj.read_text(encoding='utf-8')); d['version']=version; d['release_status']='1.0.0 complete public release'; distj.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
        except Exception as e: print('distribution.json update skipped:',e)
    # Top-level files in the install root
    for name in ('使用教程.md','README.md',f'Release-{version}.md'):
        shutil.copy2(REPO/name, staging/name)
    shutil.copy2(REPO/'assets'/'route-replay.ico', staging/'RouteReplay.ico')
    root_start=('@echo off\r\nsetlocal\r\nset "PYTHONUTF8=1"\r\nset "ROOT=%~dp0"\r\nset "ROUTE_PYTHON=%ROOT%versions\\'+version+'\\runtime\\python\\python.exe"\r\ncd /d "%ROOT%versions\\'+version+'"\r\n"%ROUTE_PYTHON%" -B "%ROOT%versions\\'+version+'\\desktop\\launch.py" --state-dir "%ROOT%data"\r\nif errorlevel 1 pause\r\n')
    (staging/'Start.cmd').write_text(root_start,encoding='utf-8')
    print('pack zip...',flush=True)
    payload=dist/f'payload-{version}.zip'
    if payload.exists(): payload.unlink()
    files=sorted(p for p in staging.rglob('*') if p.is_file())
    total=sum(p.stat().st_size for p in files); written=0; next_report=0
    with zipfile.ZipFile(payload,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6,allowZip64=True) as z:
        for p in files:
            arc=str(p.relative_to(staging)).replace(os.sep,'/')
            z.write(p,arc)
            written+=p.stat().st_size
            if written>=next_report:
                print(f'  zipped {written/1048576:.0f}/{total/1048576:.0f} MB',flush=True); next_report+=100*1048576
    print('payload MB',round(payload.stat().st_size/1048576,1),flush=True)
    out=Path(args.output) if args.output else dist/f'RouteReplay-{version}-Setup.exe'
    refs=['System.dll','System.Windows.Forms.dll','System.Drawing.dll','System.IO.Compression.dll','System.IO.Compression.FileSystem.dll','Microsoft.CSharp.dll']
    fw=Path(CSC).parent
    cmd=[CSC,'/nologo','/target:winexe','/codepage:65001','/optimize+','/win32icon:'+str(staging/'RouteReplay.ico'),'/out:'+str(out),'/resource:'+str(payload)+',payload.zip']
    cmd += ['/r:'+str(fw/r) for r in refs]
    src=(REPO/'installer'/'Installer.cs').read_text(encoding='utf-8')
    src=re.sub(r'AppVersion = "[^"]+"', 'AppVersion = "'+version+'"', src)
    src=re.sub(r'AssemblyTitle\("RouteReplay [^"]+"\)', 'AssemblyTitle("RouteReplay '+version+' Installer")', src)
    src=re.sub(r'AssemblyDescription\("RouteReplay [^"]+"\)', 'AssemblyDescription("RouteReplay '+version+' 完整安装程序")', src)
    src=re.sub(r'AssemblyVersion\("[^"]+"\)', 'AssemblyVersion("'+version+'.0")', src)
    src=re.sub(r'AssemblyFileVersion\("[^"]+"\)', 'AssemblyFileVersion("'+version+'.0")', src)
    temp_cs=dist/f'Installer-{version}.cs'; temp_cs.write_text(src,encoding='utf-8')
    cmd += [str(temp_cs)]
    print('compile installer...',flush=True)
    r=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',errors='replace')
    if r.stdout.strip(): print(r.stdout.strip())
    if r.stderr.strip(): print(r.stderr.strip())
    if r.returncode!=0: raise SystemExit('csc failed: '+str(r.returncode))
    if not out.exists(): raise SystemExit('installer output missing')
    sha=hashlib.sha256(out.read_bytes()).hexdigest()
    (out.with_suffix(out.suffix+'.sha256')).write_text(sha+'  '+out.name+'\n',encoding='ascii')
    print('OUTPUT',out,'SIZE_MB',round(out.stat().st_size/1048576,1),'SHA256',sha,flush=True)

if __name__=='__main__': main()

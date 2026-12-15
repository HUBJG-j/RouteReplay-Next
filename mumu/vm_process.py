"""Resolve a VM from its own log when WMI is unavailable, rejecting stale PID reuse."""
from datetime import datetime
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


def verified_log_pid(mumu, instance, invoke):
    folder=Path(mumu)/'vms'/instance
    header=(folder/'logs/VBox.log').read_text('utf8',errors='replace')[:32768]
    pid=re.search(r'\bProcess ID:\s*(\d+)\b',header)
    opened=re.search(r'\bLog opened\s+([^\s]+)',header)
    executable=re.search(r'\bExecutable:\s*([^\r\n]+)',header)
    uuid=re.search(r'\bVmUuid\s+<string>\s*=\s*"([0-9a-f-]+)"',header,re.I)
    if not all((pid,opened,executable,uuid)):
        raise RuntimeError('VM log lacks an unambiguous process identity')
    config=(folder/(instance+'.nemu')).read_text('utf8')
    if '<!DOCTYPE' in config.upper() or len(config)>2_000_000:
        raise RuntimeError('Invalid VM configuration')
    root=ET.fromstring(config)
    machines=[n for n in root.iter() if n.tag.rsplit('}',1)[-1]=='Machine']
    if len(machines)!=1 or machines[0].get('uuid','').strip('{}').lower()!=uuid[1].lower():
        raise RuntimeError('VM log does not match the selected VM UUID')
    selected=int(pid[1])
    command=("$vmProcess=Get-Process -Id "+str(selected)+" -ErrorAction Stop; "
             "if($vmProcess.ProcessName -ne 'MuMuVMMHeadless'){throw 'Unexpected VM process'}; "
             "@{pid=$vmProcess.Id;path=$vmProcess.Path;started=$vmProcess.StartTime.ToUniversalTime().ToString('o')} | ConvertTo-Json -Compress")
    current=json.loads(invoke('powershell.exe','-NoProfile','-Command',command,timeout=5))
    if current.get('pid')!=selected:
        raise RuntimeError('VM process identity changed')
    actual=Path(current['path']).resolve()
    expected=Path(executable[1].strip()).resolve()
    if str(actual).casefold()!=str(expected).casefold() or actual.name.lower()!='mumuvmmheadless.exe':
        raise RuntimeError('VM executable does not match its log')
    started=datetime.fromisoformat(current['started'].replace('Z','+00:00'))
    logged=datetime.fromisoformat(opened[1].replace('Z','+00:00'))
    if abs((started-logged).total_seconds())>3:
        raise RuntimeError('Stale VM log or reused PID; no VM session was opened')
    return selected

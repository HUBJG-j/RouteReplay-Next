"""Check the Frida RPC transport without querying Android applications."""
import time


def wait_for_server(device, retry_errors, timeout=8, clock=time.monotonic, sleep=time.sleep):
    deadline=clock()+timeout
    while True:
        try:
            device.enumerate_pending_spawn()
            return
        except retry_errors:
            if clock()>=deadline:
                raise
            sleep(.25)


def process_identity(text, pid):
    lines=text.strip().splitlines()
    if len(lines)!=2 or not lines[0] or not lines[1].startswith(str(pid)+' ('):
        raise RuntimeError('Target process identity is unavailable')
    fields=lines[1].rsplit(')',1)[-1].split()
    if len(fields)<20 or not fields[19].isdigit():
        raise RuntimeError('Target process lifetime is unavailable')
    return lines[0]+'|'+str(pid)+'|'+fields[19]


def wait_for_target(read_identity, expected, seconds=3, clock=time.monotonic, sleep=time.sleep):
    deadline=clock()+seconds
    while True:
        if read_identity()!=expected:
            raise RuntimeError('Target process changed during helper setup; no attach attempted')
        if clock()>=deadline:
            return
        sleep(.5)

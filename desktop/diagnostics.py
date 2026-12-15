"""Console-side visibility for started processes, commands and diagnostics.

Only records commands this control panel starts. Best-effort append-only JSONL;
never stores credentials or route passwords (none exist in this program).
"""
from datetime import datetime
import json
import threading
import time
from pathlib import Path

TAIL = 2000
RECENT = 200
LOG_LIMIT = 4 * 1024 * 1024


def _short(value, limit=TAIL):
    text = '' if value is None else str(value)
    return text if len(text) <= limit else '…' + text[-limit:]


def _iso(ts):
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec='seconds')


def _label(args):
    if not args:
        return ''
    name = Path(str(args[0])).name
    rest = ' '.join(_short(str(a), 80) for a in args[1:4])
    return _short((name + ' ' + rest).strip(), 140)


class CommandTracker:
    '''In-memory ring + per-profile append-only diagnostics journal.'''

    def __init__(self, directory, recent=RECENT):
        self.directory = Path(directory)
        self.recent = recent
        self.lock = threading.Lock()
        self.entries = []
        self.next_id = 1

    def _write(self, record):
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self.directory / 'diagnostics.jsonl'
            try:
                if path.stat().st_size > LOG_LIMIT:
                    backup = path.with_name('diagnostics.jsonl.1')
                    if backup.exists():
                        backup.unlink()
                    path.replace(backup)
            except OSError:
                pass
            with path.open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + '\n')
        except OSError:
            pass

    def event(self, kind, **fields):
        record = {'ts': _iso(time.time()), 'type': kind, **fields}
        with self.lock:
            self._write(record)
        return record

    def start(self, argv, kind='command', label='', stage='', timeout=None):
        now = time.time()
        args = [str(a) for a in argv]
        entry = {
            'id': 0, 'kind': kind, 'label': label or _label(args), 'argv': _short(' '.join(args), 400),
            'pid': None, 'stage': stage, 'status': 'running',
            'started_at': _iso(now), 'started_ts': now, 'ended_at': None, 'ended_ts': None,
            'duration': None, 'returncode': None, 'timed_out': False, 'timeout': timeout,
            'stdout': '', 'stderr': '', 'error': '',
        }
        with self.lock:
            entry['id'] = self.next_id
            self.next_id += 1
            self.entries.append(entry)
            self._write({'ts': entry['started_at'], 'type': 'command_start', **{k: entry[k] for k in ('id', 'kind', 'label', 'argv', 'stage', 'timeout')}})
            self._trim()
        return entry

    def attach(self, entry, pid):
        if entry is None:
            return
        try:
            value = int(pid)
        except (TypeError, ValueError):
            return
        with self.lock:
            entry['pid'] = value

    def finish(self, entry, returncode=None, timed_out=False, stdout='', stderr='', error=''):
        if entry is None:
            return
        now = time.time()
        with self.lock:
            if entry.get('status') != 'running':
                return
            entry['ended_at'] = _iso(now)
            entry['ended_ts'] = now
            entry['duration'] = round(now - entry['started_ts'], 3)
            entry['returncode'] = returncode
            entry['timed_out'] = bool(timed_out)
            entry['stdout'] = _short(stdout)
            entry['stderr'] = _short(stderr)
            entry['error'] = _short(error, 800)
            if timed_out:
                entry['status'] = 'timeout'
            elif returncode in (0, None):
                entry['status'] = 'done'
            else:
                entry['status'] = 'failed'
            self._write({'ts': entry['ended_at'], 'type': 'command_end', **{k: entry[k] for k in ('id', 'kind', 'label', 'argv', 'pid', 'stage', 'status', 'duration', 'returncode', 'timed_out', 'error', 'stderr')}})
            self._trim()

    def _trim(self):
        while len(self.entries) > self.recent:
            index = next((i for i, item in enumerate(self.entries) if item['status'] != 'running'), None)
            if index is None:
                break
            del self.entries[index]

    @staticmethod
    def _copy(entry):
        return json.loads(json.dumps(entry, ensure_ascii=False))

    def running(self):
        with self.lock:
            return [self._copy(e) for e in self.entries if e['status'] == 'running']

    def history(self, limit=80):
        with self.lock:
            return [self._copy(e) for e in self.entries[-limit:]]

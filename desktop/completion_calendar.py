"""Per-day completion calendar aggregated from append-only profile diagnostics."""
from datetime import date
import json
from pathlib import Path
import re
import threading

NAME_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,32}")
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
_cache = {}
_lock = threading.Lock()


def _diagnostic_entries(path):
    """Read completed `end` steps from one diagnostics file, cached by size/mtime."""
    try:
        info = path.stat()
    except OSError:
        return []
    key = str(path.resolve())
    stamp = (info.st_mtime_ns, info.st_size)
    with _lock:
        cached = _cache.get(key)
        if cached and cached[0] == stamp:
            return [dict(entry) for entry in cached[1]]
    entries = []
    seen = set()
    try:
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict):
                    continue
                if record.get("type") != "step" or record.get("phase") != "end" or record.get("status") != "done":
                    continue
                ts = record.get("ts")
                if not isinstance(ts, str) or len(ts) < 19 or not DATE_PATTERN.fullmatch(ts[:10]):
                    continue
                message = record.get("message", "")
                identity = (ts, message)
                if identity in seen:
                    continue
                seen.add(identity)
                entries.append({"ts": ts, "time": ts[11:19], "day": ts[:10], "mode": "emulator", "status": "confirmed"})
    except OSError:
        return []
    with _lock:
        _cache[key] = (stamp, entries)
    return [dict(entry) for entry in entries]


def _protocol_entries(path):
    """Read protocol submission events (one line per accepted pending run)."""
    try:
        info = path.stat()
    except OSError:
        return []
    key = str(path.resolve())
    stamp = (info.st_mtime_ns, info.st_size)
    with _lock:
        cached = _cache.get(key)
        if cached and cached[0] == stamp:
            return [dict(entry) for entry in cached[1]]
    entries = []
    seen = set()
    try:
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict) or record.get("type") != "protocol_submission" or record.get("status") != "pending":
                    continue
                ts = record.get("ts")
                if not isinstance(ts, str) or len(ts) < 19 or not DATE_PATTERN.fullmatch(ts[:10]):
                    continue
                identity = (record.get("job"), record.get("sport_id"), ts)
                if identity in seen:
                    continue
                seen.add(identity)
                entries.append({"ts": ts, "time": ts[11:19], "day": ts[:10], "mode": "protocol", "status": "pending",
                                "sport_id": str(record.get("sport_id", "")), "version": str(record.get("version", "")),
                                "sensor_ok": bool(record.get("sensor_ok", False))})
    except OSError:
        return []
    with _lock:
        _cache[key] = (stamp, entries)
    return [dict(entry) for entry in entries]


def history(data_dir, today=None):
    """Return completed-run counts grouped by day and profile."""
    data_dir = Path(data_dir)
    profiles = []
    all_entries = []
    profiles_dir = data_dir / "profiles"
    if profiles_dir.is_dir():
        folders = sorted((item for item in profiles_dir.iterdir() if item.is_dir() and NAME_PATTERN.fullmatch(item.name)),
                         key=lambda item: (item.name.casefold(), item.name))
        for folder in folders:
            profiles.append(folder.name)
            for entry in _diagnostic_entries(folder / "diagnostics.jsonl"):
                all_entries.append({**entry, "profile": folder.name})
            for entry in _protocol_entries(folder / "protocol" / "protocol_events.jsonl"):
                all_entries.append({**entry, "profile": folder.name})
    default_entries = _diagnostic_entries(data_dir / "diagnostics.jsonl")
    for entry in default_entries:
        all_entries.append({**entry, "profile": "default"})
    default_protocol = _protocol_entries(data_dir / "protocol" / "protocol_events.jsonl")
    for entry in default_protocol:
        all_entries.append({**entry, "profile": "default"})
    if (default_entries or default_protocol) and "default" not in profiles:
        profiles.append("default")
    profiles = sorted(set(profiles), key=lambda name: (name != "default", name.casefold(), name))
    days = {}
    for entry in sorted(all_entries, key=lambda item: (item["ts"], item["profile"])):
        bucket = days.setdefault(entry["day"], {"count": 0, "profiles": {}, "entries": []})
        bucket["count"] += 1
        bucket["profiles"][entry["profile"]] = bucket["profiles"].get(entry["profile"], 0) + 1
        detail = {"profile": entry["profile"], "ts": entry["ts"], "time": entry["time"],
                  "mode": entry.get("mode", "emulator"), "status": entry.get("status", "confirmed")}
        for key in ("sport_id", "version", "sensor_ok"):
            if key in entry:
                detail[key] = entry[key]
        bucket["entries"].append(detail)
    return {
        "today": date.today().isoformat() if today is None else today,
        "profiles": profiles,
        "days": days,
        "total": len(all_entries),
    }

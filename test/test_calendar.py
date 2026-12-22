"""Completion calendar aggregation and API tests."""
from pathlib import Path
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
import completion_calendar
from server import make_server

ROOT = Path(__file__).resolve().parents[1]


def step(ts, phase="end", status="done", message="已确认结束，提交结果请在原应用查看"):
    return json.dumps({"ts": ts, "type": "step", "phase": phase, "status": status, "message": message}, ensure_ascii=False)


class CompletionCalendarTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        self.jin = self.data / "profiles" / "jinnew"
        self.wang = self.data / "profiles" / "wangnew"
        self.empty = self.data / "profiles" / "empty"
        for folder in (self.jin, self.wang, self.empty):
            folder.mkdir(parents=True)
        (self.jin / "diagnostics.jsonl").write_text("\n".join([
            step("2026-12-17T13:41:01+08:00"),
            step("2026-12-17T13:41:01+08:00"),
            step("2026-12-17T13:41:02+08:00", phase="simulation"),
            step("2026-12-17T13:41:03+08:00", status="failed"),
            step("2026-12-18T22:41:47+08:00"),
            "not json",
        ]) + "\n", encoding="utf-8")
        (self.wang / "diagnostics.jsonl").write_text("\n".join([
            step("2026-12-17T13:40:40+08:00"),
            step("2026-12-18T22:41:31+08:00"),
            step("2026-12-18T22:41:32+08:00", phase="end", status="failed"),
        ]) + "\n", encoding="utf-8")
        (self.data / "diagnostics.jsonl").write_text(step("2026-12-16T09:00:00+08:00") + "\n", encoding="utf-8")

    def test_history_counts_only_completed_end_events_per_profile_and_day(self):
        result = completion_calendar.history(self.data, today="2026-12-22")
        self.assertEqual(result["today"], "2026-12-22")
        self.assertEqual(result["profiles"], ["default", "empty", "jinnew", "wangnew"])
        self.assertEqual(result["total"], 5)
        self.assertEqual(result["days"]["2026-12-16"]["count"], 1)
        self.assertEqual(result["days"]["2026-12-16"]["profiles"], {"default": 1})
        self.assertEqual(result["days"]["2026-12-17"]["count"], 2)
        self.assertEqual(result["days"]["2026-12-17"]["profiles"], {"jinnew": 1, "wangnew": 1})
        self.assertEqual([entry["time"] for entry in result["days"]["2026-12-17"]["entries"]], ["13:40:40", "13:41:01"])
        self.assertEqual(result["days"]["2026-12-18"]["count"], 2)
        self.assertEqual(result["days"]["2026-12-18"]["profiles"], {"jinnew": 1, "wangnew": 1})

    def test_append_is_picked_up_without_restart(self):
        first = completion_calendar.history(self.data)
        self.assertEqual(first["total"], 5)
        with (self.jin / "diagnostics.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(step("2026-12-22T22:45:00+08:00") + "\n")
        second = completion_calendar.history(self.data)
        self.assertEqual(second["total"], 6)
        self.assertEqual(second["days"]["2026-12-22"]["profiles"], {"jinnew": 1})

    def test_api_exposes_calendar_with_authentication(self):
        server = make_server(ROOT, self.data)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = "http://127.0.0.1:" + str(server.server_port)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with self.assertRaises(urllib.error.HTTPError):
            opener.open(urllib.request.Request(base + "/api/calendar"))
        request = urllib.request.Request(base + "/api/calendar", headers={"Authorization": "Bearer " + server.token})
        with opener.open(request) as response:
            payload = json.load(response)
        self.assertEqual(payload["total"], 5)
        self.assertEqual(payload["profiles"], ["default", "empty", "jinnew", "wangnew"])


if __name__ == "__main__":
    unittest.main()

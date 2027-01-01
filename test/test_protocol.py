"""Pure-protocol mode: mapping, auth, service, calendar and HTTP API tests."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))
from profiles import Profiles  # noqa: E402
from completion_calendar import history  # noqa: E402
from protocol_engine import dpapi, mapping  # noqa: E402
from protocol_engine.service import ProtocolService  # noqa: E402
from protocol_engine.upstream.hustrun.models import UploadResult  # noqa: E402
from protocol_engine.upstream.hustrun.cas_login import LoginResult  # noqa: E402
from protocol_engine.upstream.hustrun.pipeline import FlowReport  # noqa: E402
from server import make_server  # noqa: E402


def make_draft(points=None, **overrides):
    points = points or [[30.5126406, 114.413853], [30.5124302, 114.4134106], [30.512197, 114.413275],
                        [30.511922, 114.4132274], [30.511647, 114.413275], [30.5113519, 114.4134721],
                        [30.5112278, 114.4136911], [30.5113519, 114.4141658], [30.511647, 114.414431],
                        [30.511922, 114.4144786], [30.512197, 114.414431], [30.5124302, 114.4142954]]
    values = {"km": "2.1", "pace": "4:10", "deviation": "0", "ramp": "0", "loop": "true", "direction": "0",
              "instance": "", "mumu_home": "", "sports_version": "1.2.1", "preset": ""}
    flags = {"random_start": True, "orientation": False, "automatic": True, "fast": True}
    values.update({k: str(v) for k, v in overrides.items() if k in values})
    return {"points": points, "values": values, "flags": flags}


def valid_token():
    payload = base64.urlsafe_b64encode(json.dumps({"exp": int(time.time()) + 3600}).encode()).decode().rstrip("=")
    return "header." + payload + ".signature"


class MappingTests(unittest.TestCase):
    def test_non_loop_becomes_out_and_back(self):
        points = [[30.0, 114.0], [30.001, 114.0], [30.002, 114.0]]
        result = mapping.processed_points(points, False, 0)
        self.assertEqual(result, [(30.0, 114.0), (30.001, 114.0), (30.002, 114.0), (30.001, 114.0), (30.0, 114.0)])

    def test_loop_closes_and_direction_reverses(self):
        points = [[30.0, 114.0], [30.0, 114.001], [30.001, 114.001], [30.001, 114.0]]
        forward = mapping.processed_points(points, True, 0)
        reverse = mapping.processed_points(points, True, 1)
        self.assertEqual(forward[0], forward[-1])
        self.assertNotEqual(forward, reverse)

    def test_validation_rejects_short_distance_and_bad_pace(self):
        with self.assertRaisesRegex(ValueError, "2.0 km"):
            mapping.validate_config(make_draft() | {"km": 1.9, "pace_seconds": 240})
        with self.assertRaisesRegex(ValueError, "配速"):
            mapping.validate_config(make_draft() | {"km": 2.1, "pace_seconds": 300})

    def test_speed_bounds_stay_in_valid_band(self):
        for pace in (200, 225, 250):
            low, high = mapping.speed_bounds(pace)
            self.assertGreaterEqual(low, 4.0)
            self.assertLessEqual(high, 5.0)
            self.assertLess(low, high)

    def test_wgs84_route_is_converted_to_gcj02_for_school_map(self):
        lat, lon = mapping.wgs84_to_gcj02(30.5149383, 114.4009608)
        self.assertAlmostEqual(lat, 30.5126354, places=6)
        self.assertAlmostEqual(lon, 114.4065015, places=6)
        self.assertEqual(mapping.wgs84_to_gcj02(0.0, 0.0), (0.0, 0.0))


class DpapiTests(unittest.TestCase):
    def test_roundtrip_and_entropy_binding(self):
        blob = dpapi.protect(b"secret-value", b"profile-a")
        self.assertNotIn(b"secret-value", blob)
        self.assertEqual(dpapi.unprotect(blob, b"profile-a"), b"secret-value")
        with self.assertRaises(OSError):
            dpapi.unprotect(blob, b"profile-b")


class ProtocolServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.profiles = Profiles(ROOT, Path(self.tmp.name))
        self.profiles.save_settings("test", make_draft())
        self.service = ProtocolService(ROOT, Path(self.tmp.name), self.profiles)

    def test_preview_generates_record_without_login_or_network(self):
        result = self.service.preview("test")
        self.assertTrue(result["ok"])
        self.assertEqual(result["version"], "1.2.1")
        self.assertEqual(result["distance_km"], "2.1")
        self.assertGreater(result["points"], 100)
        options = self.service._options("test", self.service._saved_config("test"), dry_run=True)
        route = json.loads(Path(options.route_path).read_text(encoding="utf-8"))
        expected = mapping.wgs84_to_gcj02(30.5126406, 114.413853)
        self.assertAlmostEqual(route[0][0], expected[0], places=7)
        self.assertAlmostEqual(route[0][1], expected[1], places=7)
        self.assertNotAlmostEqual(route[0][0], 30.5126406, places=4)

    def test_login_challenge_dpapi_session_and_logout(self):
        calls = []
        def fake_cas(server_url, username, password, captcha_callback=None, dynamic_code_callback=None):
            calls.append((server_url, username, password))
            code = captcha_callback(b"fake-png", ".png")
            self.assertEqual(code, "AB12")
            return LoginResult(True, token=valid_token(), secret="base64secret-value", xh=username, name="测试")
        with patch("protocol_engine.auth.cas_module.cas_login", side_effect=fake_cas):
            state = self.service.login_start("test", "U123", "password-value")
            self.assertEqual(state["login"]["status"], "running")
            challenge = None
            for _ in range(100):
                state = self.service.status("test")
                if state["login"].get("challenge"):
                    challenge = state["login"]["challenge"]
                    break
                time.sleep(0.02)
            self.assertIsNotNone(challenge)
            self.assertEqual(challenge["kind"], "captcha")
            self.assertTrue(challenge["image"].startswith("data:image/png;base64,"))
            self.service.login_answer("test", challenge["id"], "AB12")
            for _ in range(100):
                state = self.service.status("test")
                if state["login"]["status"] in ("success", "failed"):
                    break
                time.sleep(0.02)
        self.assertEqual(state["login"]["status"], "success", state["login"])
        self.assertTrue(state["logged_in"])
        session_file = Path(self.tmp.name) / "profiles" / "test" / "protocol" / "session.dpapi"
        self.assertTrue(session_file.exists())
        raw = session_file.read_bytes()
        self.assertNotIn(b"base64secret-value", raw)
        self.assertNotIn(calls[0][2].encode(), raw)
        state = self.service.logout("test")
        self.assertFalse(state["logged_in"])
        self.assertFalse(session_file.exists())

    def _login(self):
        self.service._ensure("test")["session"] = {"token": valid_token(), "secret": "c2VjcmV0LXNlc3Npb24=", "xh": "U123", "name": "测试", "server_url": "https://example.invalid"}
        self.service._ensure("test")["login"] = {"status": "success", "message": "", "challenge": None}

    def test_successful_upload_appends_one_calendar_event(self):
        self._login()
        def fake_upload(config_path="", options=None, progress=None, auth=None):
            progress("[服务器] 时间 2026-01-01 10:00:00")
            progress("[生成] 测试记录")
            progress("[上传] POST /api/l/v6.1/savesports ...")
            return FlowReport(result=UploadResult(success=True, sport_id="sport-1", is_valid="0", sensor_zip_ok=True),
                              server_sport_id="sport-1", notes=[])
        with patch("protocol_engine.service.upload_route", side_effect=fake_upload):
            job_id = self.service.start("test")
            for _ in range(100):
                status = self.service.status("test")["job"]
                if status["status"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(status["status"], "complete", status)
        self.assertTrue(status["sensor_ok"])
        events = Path(self.tmp.name) / "profiles" / "test" / "protocol" / "protocol_events.jsonl"
        rows = [json.loads(line) for line in events.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sport_id"], "sport-1")
        self.assertEqual(rows[0]["job"], job_id)
        result = history(Path(self.tmp.name))
        self.assertEqual(result["total"], 1)
        day = rows[0]["day"]
        self.assertEqual(result["days"][day]["count"], 1)
        self.assertEqual(result["days"][day]["entries"][0]["mode"], "protocol")
        self.assertEqual(result["days"][day]["entries"][0]["status"], "pending")

    def test_failed_upload_does_not_count(self):
        self._login()
        def fake_upload(config_path="", options=None, progress=None, auth=None):
            progress("[上传] POST /api/l/v6.1/savesports ...")
            return FlowReport(result=UploadResult(success=False, raw_response="server rejected"), notes=[])
        with patch("protocol_engine.service.upload_route", side_effect=fake_upload):
            self.service.start("test")
            for _ in range(100):
                status = self.service.status("test")["job"]
                if status["status"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(status["status"], "failed")
        self.assertEqual(history(Path(self.tmp.name))["total"], 0)

    def test_batch_preflight_blocks_whole_batch_if_one_profile_unlogged(self):
        self._login()
        self.profiles.save_settings("other", make_draft())
        with self.assertRaisesRegex(ValueError, "尚未登录"):
            self.service.batch_start(["test", "other"])
        self.assertIsNone(self.service.batch)

    def test_expired_or_unlogged_profile_blocks_whole_batch_and_is_ineligible(self):
        self._login()
        self.profiles.save_settings("other", make_draft())
        rows = {row["name"]: row for row in self.service.batch_candidates()}
        self.assertTrue(rows["test"]["eligible"])
        self.assertFalse(rows["other"]["eligible"])
        self.assertFalse(rows["other"]["logged_in"])
        self.assertIn("尚未登录", rows["other"]["reason"])
        with self.assertRaisesRegex(ValueError, "尚未登录"):
            self.service.batch_start(["test", "other"])
        self.assertIsNone(self.service.batch)
        expired = base64.urlsafe_b64encode(json.dumps({"exp": int(time.time()) - 3600}).encode()).decode().rstrip("=")
        self.service._ensure("test")["session"]["token"] = "header." + expired + ".signature"
        rows = {row["name"]: row for row in self.service.batch_candidates()}
        self.assertFalse(rows["test"]["eligible"])
        self.assertTrue(rows["test"]["expired"])
        self.assertIn("已过期", rows["test"]["reason"])
        with self.assertRaisesRegex(ValueError, "已过期"):
            self.service.batch_start(["test"])
        self.assertIsNone(self.service.batch)

    def test_qr_login_saves_session_and_exposes_qr(self):
        release = threading.Event()
        def fake_qr(server_url, qr_callback=None, cancelled=None, timeout=180):
            qr_callback("https://pass.hust.edu.cn/cas/qyQrLogin?uuid=test&service=encoded")
            release.wait(3)
            return LoginResult(True, token=valid_token(), secret="base64secret-value", xh="U456", name="扫码测试")
        try:
            with patch("protocol_engine.auth.cas_module.cas_qr_login", side_effect=fake_qr):
                state = self.service.login_qr_start("test")
                self.assertEqual(state["login"]["method"], "qr")
                for _ in range(100):
                    state = self.service.status("test")
                    if state["login"].get("qr"):
                        break
                    time.sleep(0.02)
                self.assertIn("qyQrLogin", state["login"]["qr"])
                self.assertEqual(state["login"]["status"], "running")
                release.set()
                for _ in range(100):
                    state = self.service.status("test")
                    if state["login"]["status"] in ("success", "failed"):
                        break
                    time.sleep(0.02)
        finally:
            release.set()
        self.assertEqual(state["login"]["status"], "success", state["login"])
        self.assertTrue(state["logged_in"])
        self.assertEqual(state["username"], "U456")
        self.assertTrue((Path(self.tmp.name) / "profiles" / "test" / "protocol" / "session.dpapi").exists())

    def test_set_sports_version_persists_and_blocks_while_running(self):
        state = self.service.set_version("test", "1.1.0")
        self.assertEqual(state["version"], "1.1.0")
        self.assertEqual(self.service._saved_config("test")["sports_version"], "1.1.0")
        state = self.service.set_version("test", "1.2.1")
        self.assertEqual(state["version"], "1.2.1")
        with self.assertRaisesRegex(ValueError, "不支持"):
            self.service.set_version("test", "9.9.9")
        self.service._ensure("test")["job"] = {"status": "running"}
        with self.assertRaisesRegex(ValueError, "上传进行中"):
            self.service.set_version("test", "1.1.0")

    def test_check_uses_supplied_auth(self):
        self._login()
        captured = {}
        def fake_check(config_path="", progress=None, auth=None):
            captured["xh"] = auth.xh
            return {"ok": True, "message": "ok", "token_present": True, "token_expired": False, "secret_present": True, "server_time": 1, "in_sport_time": True}
        with patch("protocol_engine.service.check_session", side_effect=fake_check):
            result = self.service.check("test")
        self.assertTrue(result["ok"])
        self.assertEqual(captured["xh"], "U123")

    def test_ambiguous_submit_timeout_is_unknown_and_not_counted(self):
        self._login()
        def fake_upload(config_path="", options=None, progress=None, auth=None):
            progress("[上传] POST /api/l/v6.1/savesports ...")
            return FlowReport(result=UploadResult(success=False, raw_response="Read timed out", http_status=0), notes=[])
        with patch("protocol_engine.service.upload_route", side_effect=fake_upload):
            self.service.start("test")
            for _ in range(100):
                status = self.service.status("test")["job"]
                if status["status"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(status["status"], "unknown", status)
        self.assertIn("不会自动重试", status["message"])
        self.assertEqual(history(Path(self.tmp.name))["total"], 0)

    def test_sensor_retry_does_not_double_count(self):
        self._login()
        def fake_upload(config_path="", options=None, progress=None, auth=None):
            progress("[上传] POST /api/l/v6.1/savesports ...")
            return FlowReport(result=UploadResult(success=True, sport_id="sport-2", sensor_zip_ok=False),
                              record=SimpleNamespace(duration_seconds=510), server_sport_id="sport-2", notes=[])
        with patch("protocol_engine.service.upload_route", side_effect=fake_upload):
            self.service.start("test")
            for _ in range(100):
                status = self.service.status("test")["job"]
                if status["status"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(status["status"], "complete", status)
        self.assertFalse(status["sensor_ok"])
        self.assertEqual(history(Path(self.tmp.name))["total"], 1)
        with patch("protocol_engine.service.make_sensor_trace", return_value="[]"), \
             patch("protocol_engine.service.prepare_sensor_zip_upload", return_value=("f.txt", b"abc")), \
             patch("protocol_engine.service.upload_sensor_zip", return_value=True):
            result = self.service.retry_sensor("test")
        self.assertTrue(result["job"]["sensor_ok"])
        self.assertEqual(history(Path(self.tmp.name))["total"], 1)


class ProtocolServerTests(unittest.TestCase):
    def test_protocol_endpoints_require_token_and_expose_preview(self):
        with tempfile.TemporaryDirectory() as folder:
            server = make_server(ROOT, folder)
            server.profiles.save_settings("test", make_draft())
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            base = "http://127.0.0.1:" + str(server.server_port)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with self.assertRaises(urllib.error.HTTPError):
                opener.open(base + "/api/protocol/status?profile=test")
            request = urllib.request.Request(base + "/api/protocol/status?profile=test", headers={"Authorization": "Bearer " + server.token})
            with opener.open(request) as response:
                payload = json.load(response)
            self.assertEqual(payload["profile"], "test")
            self.assertEqual(payload["version"], "1.2.1")
            self.assertFalse(payload["logged_in"])
            preview = urllib.request.Request(base + "/api/protocol/preview?profile=test", data=b"{}",
                                             headers={"Authorization": "Bearer " + server.token, "Content-Type": "application/json"})
            with opener.open(preview) as response:
                result = json.load(response)
            self.assertTrue(result["ok"])
            self.assertEqual(result["distance_km"], "2.1")
            self.assertNotIn("token", json.dumps(payload).lower())


    def test_gate_hides_default_and_version_endpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            server = make_server(ROOT, folder)
            server.profiles.save_settings('test', make_draft())
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.shutdown)
            self.addCleanup(server.server_close)
            base = 'http://127.0.0.1:' + str(server.server_port)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def request(path, data=None):
                headers = {'Authorization': 'Bearer ' + server.token}
                body = None
                if data is not None:
                    headers['Content-Type'] = 'application/json'
                    body = json.dumps(data).encode()
                with opener.open(urllib.request.Request(base + path, data=body, headers=headers)) as response:
                    return json.load(response)
            self.assertEqual(request('/api/gate')['profiles'], ['test'])
            result = request('/api/protocol/version?profile=test', {'version': '1.1.0'})
            self.assertEqual(result['version'], '1.1.0')
            self.assertEqual(server.profiles.settings('test')['draft']['values']['sports_version'], '1.1.0')

if __name__ == "__main__":
    unittest.main()

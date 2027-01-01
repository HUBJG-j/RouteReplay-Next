"""Per-profile pure-protocol workflow: login, preview, upload, sensor retry, batch."""
import datetime
import json
import os
from pathlib import Path
import secrets
import threading
import time
import uuid

from . import auth as auth_module
from . import dpapi
from . import mapping
from .upstream.hustrun.models import AuthConfig
from .upstream.hustrun.pipeline import UploadOptions, upload_route, check_session
from .upstream.hustrun.generator import make_sensor_trace
from .upstream.hustrun.sensor import prepare_sensor_zip_upload
from .upstream.hustrun.http_client import upload_sensor_zip
from .upstream.hustrun.signer import PythonSigner
from .versions import profile_for, DEFAULT_SERVER_URL
from profiles import saved_configuration


class _Cancelled(Exception):
    pass


def _now():
    return datetime.datetime.now().astimezone()


def _iso():
    return _now().isoformat(timespec="seconds")


def _atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def _sanitize(text, secrets=()):
    value = str(text)
    for secret in secrets:
        if secret and len(str(secret)) >= 4:
            value = value.replace(str(secret), "***")
    return value[:1200]


class ProtocolService:
    def __init__(self, root, data_dir, profiles):
        self.root = Path(root)
        self.data_dir = Path(data_dir)
        self.profiles = profiles
        self.lock = threading.RLock()
        self.states = {}
        self.batch = None
        self.batch_condition = threading.Condition()

    # ---- paths / state -------------------------------------------------
    def _profile_data(self, name):
        if name == "default":
            return self.data_dir
        return self.data_dir / "profiles" / name

    def _proto_dir(self, name):
        path = self._profile_data(name) / "protocol"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _default_state(self):
        return {
            "login_job": None,
            "login": {"status": "idle", "message": "", "challenge": None},
            "session": None,
            "job": {"id": "", "status": "idle", "stage": "", "message": "尚未开始协议上传", "logs": []},
            "cancel": threading.Event(),
        }

    def _ensure(self, name):
        self.profiles.get(name)
        with self.lock:
            if name in self.states:
                return self.states[name]
            state = self._default_state()
            proto = self._proto_dir(name)
            state["session"] = auth_module.load_session(str(proto), name)
            job_path = proto / "job.json"
            try:
                saved = json.loads(job_path.read_text(encoding="utf-8"))
                if isinstance(saved, dict) and saved.get("id"):
                    state["job"] = saved
                    if saved.get("status") == "running":
                        saved.update(status="interrupted", message="应用重启导致协议任务中断；请先手动核对账号记录，程序不会自动重试", stage=saved.get("stage", ""))
                        _atomic_json(job_path, saved)
            except (OSError, ValueError):
                pass
            self.states[name] = state
            return state

    def _save_job(self, name):
        state = self._ensure(name)
        with self.lock:
            _atomic_json(self._proto_dir(name) / "job.json", state["job"])

    # ---- auth ----------------------------------------------------------
    def _device(self, name):
        path = self._proto_dir(name) / "device.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("imei"):
                return data
        except (OSError, ValueError):
            pass
        data = {"imei": str(uuid.uuid4()), "oaid": "", "is_root": False, "v1_seed": ""}
        _atomic_json(path, data)
        return data

    def _auth(self, name, version, session, require_login=True):
        profile = profile_for(version)
        device = self._device(name)
        session = session or {}
        token = session.get("token", "")
        secret = session.get("secret", "")
        auth = AuthConfig(
            token=token, secret=secret,
            sign=session.get("sign", ""), timestamp=session.get("timestamp", ""),
            web_view_time=session.get("web_view_time", ""),
            xh=session.get("xh", "") or (session.get("username", "") if not require_login else ""),
            name=session.get("name", ""),
            server_url=session.get("server_url", DEFAULT_SERVER_URL),
            login_out_time=session.get("login_out_time", ""),
            aes_encoding="base64", token_header="cgAuthorization",
            imei=device.get("imei", ""), oaid=device.get("oaid", ""),
            user_agent=profile.user_agent, app_key="", v1_seed=device.get("v1_seed", ""),
            is_root=bool(device.get("is_root", False)),
            phone_version=profile.phone_version, skip_sensor=False,
        )
        if require_login:
            if auth.missing_session_fields:
                raise ValueError("该配置尚未登录协议账号，请先在协议模式登录")
            if auth.is_token_expired:
                raise ValueError("协议登录已过期，请重新登录")
        return auth

    def _session_status(self, session):
        if not session:
            return False, False, "", ""
        expired = True
        try:
            probe = AuthConfig(token=session.get("token", ""), secret=session.get("secret", ""), sign="", timestamp="", web_view_time="", xh="", name="")
            expired = probe.is_token_expired
        except Exception:
            expired = True
        return bool(session.get("token") and session.get("secret") and not expired), expired, session.get("xh") or session.get("username", ""), session.get("name", "")

    def _saved_config(self, name):
        settings = self.profiles.settings(name)
        if settings.get("draft") is None:
            raise ValueError("该配置尚未保存参数，请先到配置模式保存")
        try:
            return saved_configuration(settings["draft"])
        except Exception as exc:
            raise ValueError("已保存参数无效：" + str(exc)) from None

    # ---- status / login -------------------------------------------------
    def _login_snapshot(self, state):
        job = state.get("login_job")
        if job is not None and job.thread is not None and job.thread.is_alive():
            snapshot = job.snapshot()
            if snapshot.get("status") == "running":
                return snapshot
            return dict(state.get("login") or {"status": "running", "message": "正在保存登录状态…", "challenge": None})
        return dict(state.get("login") or {"status": "idle", "message": "", "challenge": None})

    def status(self, name):
        state = self._ensure(name)
        with self.lock:
            session = state.get("session")
            logged_in, expired, username, display = self._session_status(session)
            config = None
            config_error = None
            try:
                config = self._saved_config(name)
            except Exception as exc:
                config_error = str(exc)
            summary = None
            if config:
                try:
                    mapping.validate_config(config)
                    mapping.speed_bounds(config["pace_seconds"])
                except Exception as exc:
                    config_error = str(exc)
                sec = int(config.get("pace_seconds", 0))
                summary = {
                    "km": config.get("km"),
                    "pace": "%d:%02d" % (sec // 60, sec % 60),
                    "points": len(config.get("points") or []),
                    "loop": "成环" if config.get("loop", True) else "来回",
                    "direction": {0: "按选点顺序", 1: "顺时针", 2: "逆时针"}.get(int(config.get("direction", 0)), "按选点顺序"),
                    "random_start": bool(config.get("random_start", True)),
                    "sports_version": config.get("sports_version"),
                    "instance": config.get("instance", ""),
                }
            job = json.loads(json.dumps(state.get("job", {}), ensure_ascii=False))
            login = self._login_snapshot(state)
            batch = json.loads(json.dumps(self.batch, ensure_ascii=False)) if self.batch else None
        version = config.get("sports_version") if config else None
        profile = None
        if version:
            try:
                p = profile_for(version)
                profile = {"version": p.version, "label": p.label, "sensor_hz": p.sensor_hz}
            except Exception:
                profile = None
        return {
            "profile": name,
            "logged_in": logged_in,
            "expired": expired,
            "username": username,
            "display_name": display,
            "login": login,
            "job": job,
            "version": version,
            "version_profile": profile,
            "summary": summary,
            "config_error": config_error,
            "emulator_busy": self._emulator_busy(name),
            "batch": batch,
            "batch_candidates": self.batch_candidates(),
        }

    def login_start(self, name, username, password):
        username = str(username or "").strip()
        password = str(password or "")
        if not username or not password:
            raise ValueError("请输入学号和密码")
        state = self._ensure(name)
        with self.lock:
            if state.get("job", {}).get("status") == "running":
                raise ValueError("协议上传进行中，不能切换登录")
            old = state.get("login_job")
            if old is not None and old.thread is not None and old.thread.is_alive():
                raise ValueError("登录正在进行中，请先完成验证码或取消登录")
            job = auth_module.LoginJob(name, DEFAULT_SERVER_URL, username, password)
            state["login_job"] = job
            state["login"] = {"status": "running", "message": "正在登录…", "challenge": None, "method": "password", "qr": ""}
            state["session"] = state.get("session")
            thread = threading.Thread(target=self._run_login, args=(name, job), name="route-protocol-login-wrapper-" + name, daemon=True)
            job.thread = thread
            thread.start()
        return self.status(name)

    def login_qr_start(self, name):
        state = self._ensure(name)
        with self.lock:
            if state.get("job", {}).get("status") == "running":
                raise ValueError("协议上传进行中，不能切换登录")
            old = state.get("login_job")
            if old is not None and old.thread is not None and old.thread.is_alive():
                raise ValueError("登录正在进行中，请先完成验证码或取消登录")
            job = auth_module.LoginJob(name, DEFAULT_SERVER_URL, "", "", method="qr")
            state["login_job"] = job
            state["login"] = {"status": "running", "message": "正在获取扫码登录二维码…",
                              "challenge": None, "method": "qr", "qr": ""}
            thread = threading.Thread(target=self._run_login, args=(name, job),
                                      name="route-protocol-login-wrapper-" + name, daemon=True)
            job.thread = thread
            thread.start()
        return self.status(name)

    def _run_login(self, name, job):
        job.run()
        state = self._ensure(name)
        if job.status == "success" and job.result is not None:
            try:
                session = auth_module.session_from_login(job.result, job.username or job.result.xh)
                auth_module.save_session(str(self._proto_dir(name)), name, session)
                with self.lock:
                    state["session"] = session
                    state["login"] = {"status": "success", "message": "登录成功，凭证已加密保存", "challenge": None}
            except Exception as exc:
                with self.lock:
                    state["login"] = {"status": "failed", "message": "登录成功但本地保存失败：" + _sanitize(exc), "challenge": None}
        else:
            with self.lock:
                state["login"] = {"status": job.status, "message": _sanitize(job.message),
                                 "challenge": None, "method": job.method, "qr": job.qr}

    def login_answer(self, name, challenge_id, value):
        state = self._ensure(name)
        job = state.get("login_job")
        if job is None:
            raise ValueError("当前没有登录任务")
        job.answer(challenge_id, value)
        return self.status(name)

    def login_cancel(self, name):
        state = self._ensure(name)
        job = state.get("login_job")
        if job is not None:
            job.cancel()
        return self.status(name)

    def logout(self, name):
        state = self._ensure(name)
        with self.lock:
            if state.get("job", {}).get("status") == "running":
                raise ValueError("协议上传进行中，不能退出登录")
            job = state.get("login_job")
            if job is not None and job.thread is not None and job.thread.is_alive():
                job.cancel()
            auth_module.clear_session(self._proto_dir(name))
            state["session"] = None
            state["login"] = {"status": "idle", "message": "已退出协议登录", "challenge": None, "method": "", "qr": ""}
        return self.status(name)

    # ---- check / preview ------------------------------------------------
    def check(self, name):
        state = self._ensure(name)
        if state.get("job", {}).get("status") == "running":
            raise ValueError("协议上传进行中，请稍后自检")
        config = self._saved_config(name)
        version = config["sports_version"]
        auth = self._auth(name, version, state.get("session"), require_login=True)
        logs = []
        progress = lambda message: logs.append(_sanitize(message, (auth.token, auth.secret)))
        result = check_session(auth=auth, progress=progress)
        return {
            "ok": bool(result.get("ok")),
            "message": _sanitize(result.get("message", ""), (auth.token, auth.secret)),
            "token_present": bool(result.get("token_present")),
            "token_expired": bool(result.get("token_expired")),
            "secret_present": bool(result.get("secret_present")),
            "server_time": result.get("server_time"),
            "in_sport_time": result.get("in_sport_time"),
            "http_status": result.get("http_status"),
            "api_code": result.get("api_code"),
            "logs": logs,
            "version": version,
        }

    def _options(self, name, config, dry_run=False, seed=None):
        version = config["sports_version"]
        profile = profile_for(version)
        route_path = self._proto_dir(name) / ("preview-route.json" if dry_run else "route.json")
        route = mapping.route_options(config, route_path)
        return UploadOptions(
            route_path=route["route_path"],
            target_distance_m=route["target_distance_m"],
            min_speed_mps=route["min_speed_mps"],
            max_speed_mps=route["max_speed_mps"],
            start_offset_m=route["start_offset_m"],
            sensor_hz=profile.sensor_hz,
            seed=seed,
            skip_sensor=False,
            dry_run=dry_run,
            route_id="7",
            route_name="跑步-男生",
        )

    def preview(self, name):
        state = self._ensure(name)
        with self.lock:
            if state.get("job", {}).get("status") == "running":
                raise ValueError("协议上传进行中，请稍后生成预览")
            config = self._saved_config(name)
            version = config["sports_version"]
            auth = self._auth(name, version, state.get("session"), require_login=False)
            options = self._options(name, config, dry_run=True)
        logs = []
        progress = lambda message: logs.append(_sanitize(message, (auth.token, auth.secret)))
        report = upload_route(auth=auth, options=options, progress=progress)
        record = report.record
        if record is None:
            raise ValueError(_sanitize(report.result.raw_response or "生成预览失败", (auth.token, auth.secret)))
        return {
            "ok": True,
            "version": version,
            "distance_km": record.dllc,
            "duration": record.dl_time,
            "points": len(record.points),
            "avg_speed": record.avg_speed,
            "avg_pace": record.avg_pace,
            "steps": record.dl_time,
            "logs": logs,
        }

    # ---- run ------------------------------------------------------------
    def _emulator_busy(self, name):
        try:
            return bool(self.profiles.get(name).busy)
        except Exception:
            return False

    def _view_busy(self, name):
        try:
            return bool(self.profiles.view_busy(name))
        except Exception:
            return False

    def _preflight(self, name, config, state):
        if state.get("job", {}).get("status") == "running":
            raise ValueError("该配置已有协议任务在运行")
        if self._emulator_busy(name):
            raise ValueError("该配置的模拟器回放正在运行，不能同时提交协议任务")
        if self._view_busy(name):
            raise ValueError("该配置正在使用看成绩模式，不能同时提交协议任务")
        if state.get("login_job") is not None and state["login_job"].thread is not None and state["login_job"].thread.is_alive():
            raise ValueError("该配置正在登录，不能启动协议任务")
        mapping.validate_config(config)
        self._auth(name, config["sports_version"], state.get("session"), require_login=True)

    def _start_job(self, name, config):
        state = self._ensure(name)
        with self.lock:
            self._preflight(name, config, state)
            auth = self._auth(name, config["sports_version"], state.get("session"), require_login=True)
            options = self._options(name, config, dry_run=False)
            job_id = secrets.token_hex(16)
            state["cancel"] = threading.Event()
            state["job"] = {
                "id": job_id,
                "status": "running",
                "stage": "checking",
                "message": "正在检查账号与参数…",
                "started_at": _iso(),
                "logs": [],
                "version": config["sports_version"],
                "distance_km": config["km"],
                "pace_seconds": config["pace_seconds"],
                "sport_id": "",
                "sensor_ok": None,
            }
            self._save_job(name)
            thread = threading.Thread(target=self._run_job, args=(name, job_id, auth, options, state["cancel"]), name="route-protocol-job-" + name, daemon=True)
            thread.start()
            return job_id

    def start(self, name):
        state = self._ensure(name)
        with self.lock:
            if self.batch and self.batch.get("running"):
                raise ValueError("批量协议任务正在运行")
            config = self._saved_config(name)
            self._preflight(name, config, state)
            return self._start_job(name, config)

    def _progress(self, name, job_id, auth, stage_ref, cancel, message):
        text = _sanitize(message, (auth.token, auth.secret))
        if "[服务器]" in text or "[时段]" in text:
            stage_ref["stage"] = "prepare"
        elif "[生成]" in text:
            stage_ref["stage"] = "generate"
        elif "[上传]" in text:
            stage_ref["stage"] = "submit"
        elif "[传感器]" in text:
            stage_ref["stage"] = "sensor"
        state = self._ensure(name)
        with self.lock:
            job = state.get("job") or {}
            if job.get("id") != job_id:
                return
            logs = job.get("logs") or []
            logs.append(text)
            job["logs"] = logs[-200:]
            job["stage"] = stage_ref.get("stage", job.get("stage", ""))
            job["message"] = text
            if cancel.is_set() and stage_ref.get("stage") not in ("submit", "sensor"):
                raise _Cancelled()

    def _run_job(self, name, job_id, auth, options, cancel):
        state = self._ensure(name)
        stage_ref = {"stage": "checking"}
        progress = lambda message: self._progress(name, job_id, auth, stage_ref, cancel, message)
        report = None
        failure = None
        try:
            report = upload_route(auth=auth, options=options, progress=progress)
        except _Cancelled:
            failure = ("cancelled", "已取消，未提交记录")
        except Exception as exc:
            failure = ("failed", _sanitize(type(exc).__name__ + ": " + str(exc), (auth.token, auth.secret)))
        with self.lock:
            job = state.get("job") or {}
            if job.get("id") != job_id:
                return
            if failure is not None:
                status, message = failure
                job.update(status=status, message=message, error=("" if status == "cancelled" else message), finished_at=_iso())
            elif report is None:
                job.update(status="failed", message="协议流程没有返回结果", error="协议流程没有返回结果", finished_at=_iso())
            else:
                result = report.result
                notes = [n for n in (report.notes or []) if n]
                sport_id = result.sport_id or report.server_sport_id or ""
                if result.success and sport_id and not result.in_valid_reason:
                    event_day = _now().strftime("%Y-%m-%d")
                    event_time = _now().strftime("%H:%M:%S")
                    event = {
                        "type": "protocol_submission",
                        "status": "pending",
                        "ts": _now().isoformat(timespec="seconds"),
                        "day": event_day,
                        "time": event_time,
                        "profile": name,
                        "job": job_id,
                        "sport_id": sport_id,
                        "version": job.get("version", ""),
                        "distance_km": job.get("distance_km"),
                        "sensor_ok": bool(result.sensor_zip_ok),
                    }
                    self._append_event(name, event)
                    warning = "" if result.sensor_zip_ok else "主记录已提交，但传感器上传失败；可稍后单独补传，本次已计入 1 次。"
                    job.update(status="complete", stage="done", message="上传成功，已计入完成日历（待审）" + ("；" + warning if warning else ""),
                               sport_id=sport_id, sensor_ok=bool(result.sensor_zip_ok), warning=warning,
                               sensor_duration_seconds=(record.duration_seconds if (record := report.record) is not None else None),
                               sensor_hz=options.sensor_hz, notes=notes, finished_at=_iso(), event_date=event_day, event_time=event_time)
                else:
                    raw = result.raw_response or result.api_message or "; ".join(notes) or "上传失败"
                    message = _sanitize(raw, (auth.token, auth.secret))
                    transient = any(word in message.lower() for word in ("timed out", "timeout", "connection", "network", "网络请求失败", "连接"))
                    if stage_ref.get("stage") in ("submit", "sensor") and result.http_status == 0 and transient:
                        message = "提交结果未知（请求已发出但未收到确认）：" + message + "；请先手动核对原应用/学校记录，程序不会自动重试"
                        job.update(status="unknown", stage=stage_ref.get("stage", ""), message=message, error=message,
                                   sport_id=sport_id, notes=notes, finished_at=_iso())
                    else:
                        job.update(status="failed", stage=stage_ref.get("stage", ""), message=message, error=message,
                                   sport_id=sport_id, notes=notes, finished_at=_iso())
            self._save_job(name)

    def _append_event(self, name, event):
        path = self._proto_dir(name) / "protocol_events.jsonl"
        seen = set()
        if path.exists():
            try:
                for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                    try:
                        record = json.loads(line)
                        if isinstance(record, dict):
                            seen.add((record.get("job"), record.get("type")))
                    except ValueError:
                        continue
            except OSError:
                pass
        if (event.get("job"), event.get("type")) in seen:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")

    def retry_sensor(self, name):
        state = self._ensure(name)
        with self.lock:
            job = state.get("job") or {}
            if job.get("status") != "complete" or job.get("sensor_ok") is not False:
                raise ValueError("当前没有需要补传传感器的协议记录")
            sport_id = job.get("sport_id") or ""
            duration = job.get("sensor_duration_seconds")
            if not sport_id or not duration:
                raise ValueError("缺少补传所需的 sportId 或时长")
            version = job.get("version") or self._saved_config(name)["sports_version"]
            auth = self._auth(name, version, state.get("session"), require_login=True)
            sensor_hz = int(job.get("sensor_hz") or 20)
        try:
            sensor_text = make_sensor_trace(int(duration), sample_hz=sensor_hz)
            filename, zip_b64 = prepare_sensor_zip_upload(sensor_text, sport_id)
            ok = upload_sensor_zip(auth, sport_id, zip_b64, filename=filename, signer=PythonSigner())
        except Exception as exc:
            message = _sanitize(type(exc).__name__ + ": " + str(exc), (auth.token, auth.secret))
            ok = False
        with self.lock:
            if ok:
                job["sensor_ok"] = True
                job["warning"] = ""
                job["message"] = "传感器补传成功；主记录已提交，保持日历中的 1 次计数"
            else:
                job["warning"] = "传感器补传仍失败" + (("：" + message) if 'message' in locals() else "")
                job["message"] = "主记录已提交并计入 1 次；传感器补传未成功" + (("：" + message) if 'message' in locals() else "")
            self._save_job(name)
        return self.status(name)

    def stop(self, name):
        state = self._ensure(name)
        with self.lock:
            job = state.get("job") or {}
            if job.get("status") != "running":
                raise ValueError("当前没有运行中的协议任务")
            stage = job.get("stage", "")
            if stage in ("submit", "sensor"):
                raise ValueError("提交请求已经发出，无法安全取消；请等待结果，程序不会自动重试或撤回")
            state["cancel"].set()
            job["message"] = "正在取消…"
            self._save_job(name)
        return self.status(name)

    def busy_for(self, name):
        state = self._ensure(name)
        with self.lock:
            if (state.get("job") or {}).get("status") == "running":
                return True
            batch = self.batch or {}
            return bool(batch.get("running") and name in (batch.get("names") or []))

    def login_busy(self, name):
        state = self._ensure(name)
        job = state.get("login_job")
        return bool(job is not None and job.thread is not None and job.thread.is_alive())

    def idle(self):
        with self.lock:
            if self.batch and self.batch.get("running"):
                return False
            for state in self.states.values():
                if (state.get("job") or {}).get("status") == "running":
                    return False
                job = state.get("login_job")
                if job is not None and job.thread is not None and job.thread.is_alive():
                    return False
            return True

    def batch_status(self):
        with self.lock:
            return json.loads(json.dumps(self.batch, ensure_ascii=False)) if self.batch else None

    # ---- batch ----------------------------------------------------------
    def batch_candidates(self):
        """Read-only eligibility map used by the batch picker and its test."""
        rows = []
        for name in self.profiles.names():
            state = self._ensure(name)
            session = state.get("session")
            logged_in, expired, username, display = self._session_status(session)
            reason = ""
            try:
                config = self._saved_config(name)
                self._preflight(name, config, state)
            except Exception as exc:
                config = None
                reason = str(exc)
            rows.append({"name": name, "logged_in": logged_in, "expired": expired,
                         "username": username, "display_name": display,
                         "eligible": not reason, "reason": reason})
        return rows

    def set_version(self, name, version):
        version = str(version or "").strip()
        profile_for(version)
        state = self._ensure(name)
        with self.lock:
            if state.get("job", {}).get("status") == "running":
                raise ValueError("协议上传进行中，不能切换体育应用版本")
            if self.batch and self.batch.get("running"):
                raise ValueError("批量协议任务进行中，不能切换体育应用版本")
            old = state.get("login_job")
            if old is not None and old.thread is not None and old.thread.is_alive():
                raise ValueError("协议登录进行中，不能切换体育应用版本")
            if self._emulator_busy(name) or self._view_busy(name):
                raise ValueError("该配置的模拟器流程正在运行，不能切换体育应用版本")
            self.profiles.set_sports_version(name, version)
        return self.status(name)

    def batch_start(self, names):
        if not isinstance(names, list) or not names:
            raise ValueError("请选择要批量提交的配置")
        normalized = []
        known = {n.casefold(): n for n in self.profiles.names()}
        for raw in names:
            name = str(raw)
            if name.casefold() not in known:
                raise ValueError("配置不存在：" + name)
            name = known[name.casefold()]
            if name not in normalized:
                normalized.append(name)
        with self.lock:
            if self.batch and self.batch.get("running"):
                raise ValueError("已有批量协议任务正在运行")
            prepared = []
            for name in normalized:
                state = self._ensure(name)
                config = self._saved_config(name)
                self._preflight(name, config, state)
                prepared.append((name, config))
            batch_id = secrets.token_hex(16)
            self.batch = {
                "id": batch_id, "running": True, "created": _iso(), "names": normalized,
                "results": [], "index": 0, "message": "批量协议任务正在运行",
            }
            thread = threading.Thread(target=self._run_batch, args=(batch_id, prepared), name="route-protocol-batch", daemon=True)
            thread.start()
            return json.loads(json.dumps(self.batch, ensure_ascii=False))

    def _run_batch(self, batch_id, prepared):
        for name, config in prepared:
            with self.lock:
                if not self.batch or self.batch.get("id") != batch_id:
                    return
                self.batch["index"] = len(self.batch["results"])
            try:
                job_id = self._start_job(name, config)
                deadline = time.time() + 600
                while time.time() < deadline:
                    state = self._ensure(name)
                    with self.lock:
                        status = (state.get("job") or {}).get("status")
                    if status != "running":
                        break
                    time.sleep(0.25)
                state = self._ensure(name)
                with self.lock:
                    job = dict(state.get("job") or {})
                row = {"name": name, "job": job_id, "status": job.get("status", "unknown"), "message": job.get("message", ""), "sport_id": job.get("sport_id", "")}
            except Exception as exc:
                row = {"name": name, "status": "failed", "message": _sanitize(exc)}
            with self.lock:
                if self.batch and self.batch.get("id") == batch_id:
                    self.batch["results"].append(row)
        with self.lock:
            if self.batch and self.batch.get("id") == batch_id:
                self.batch["running"] = False
                self.batch["index"] = len(self.batch["results"])
                self.batch["message"] = "批量协议任务已完成"
        with self.batch_condition:
            self.batch_condition.notify_all()

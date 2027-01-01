"""Protocol account login with interactive CAPTCHA and DPAPI session storage."""
import base64
import json
import os
from pathlib import Path
import threading
import time

from . import dpapi
from .upstream.hustrun import cas_login as cas_module
from .versions import DEFAULT_SERVER_URL

CHALLENGE_TIMEOUT = 180


class LoginCancelled(Exception):
    pass


def _sanitize(text, secrets=()):
    value = str(text)
    for secret in secrets:
        if secret and len(str(secret)) >= 4:
            value = value.replace(str(secret), "***")
    return value[:1000]


def session_path(proto_dir):
    return Path(proto_dir) / "session.dpapi"


def load_session(proto_dir, profile):
    path = session_path(proto_dir)
    if not path.exists():
        return None
    try:
        raw = dpapi.unprotect(path.read_bytes(), _entropy(profile))
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def save_session(proto_dir, profile, session):
    path = session_path(proto_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(session, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    protected = dpapi.protect(raw, _entropy(profile))
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(protected)
    os.replace(temp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def clear_session(proto_dir):
    try:
        session_path(proto_dir).unlink()
    except OSError:
        pass


def _entropy(profile):
    return ("RouteReplay-Protocol:" + profile).encode("utf-8")


class LoginJob:
    """Runs CAS login in one thread and lets the UI answer captcha prompts."""

    def __init__(self, profile, server_url, username, password, method='password'):
        self.profile = profile
        self.server_url = server_url
        self.username = username
        self._password = password
        self.method = method
        self.qr = ''
        self.condition = threading.Condition()
        self.challenge = None
        self._challenge_id = 0
        self._answer = None
        self._answered = threading.Event()
        self._cancelled = False
        self.status = "running"
        self.message = "正在打开统一身份认证…"
        self.result = None
        self.trace = []
        self.thread = None

    def snapshot(self):
        with self.condition:
            return {
                "status": self.status,
                "message": self.message,
                "challenge": dict(self.challenge) if self.challenge else None,
                "method": self.method,
                "qr": self.qr,
            }

    def _set_qr(self, payload):
        with self.condition:
            if self._cancelled or self.status != "running":
                return
            self.qr = str(payload or "")
            self.message = "请使用企业微信扫描二维码登录"
            self.condition.notify_all()

    def answer(self, challenge_id, value):
        with self.condition:
            if self.status != "running" or not self.challenge:
                raise ValueError("当前没有待输入的验证码")
            if int(challenge_id) != int(self.challenge.get("id", 0)):
                raise ValueError("验证码请求已过期，请按最新页面输入")
            self._answer = str(value or "").strip()
            self.challenge = None
            self.condition.notify_all()
            self._answered.set()
        return self.snapshot()

    def cancel(self):
        with self.condition:
            self._cancelled = True
            self.message = "登录已取消"
            self.challenge = None
            self._answer = None
            self.condition.notify_all()
            self._answered.set()

    def _ask(self, kind, image=None, suffix="", message=""):
        with self.condition:
            if self._cancelled:
                raise LoginCancelled()
            self._challenge_id += 1
            challenge = {"id": self._challenge_id, "kind": kind, "message": message}
            if kind == "captcha":
                mime = "image/png" if suffix.lower() in (".png",) else "image/jpeg" if suffix.lower() in (".jpg", ".jpeg") else "image/png"
                challenge["image"] = "data:" + mime + ";base64," + base64.b64encode(image or b"").decode("ascii")
                challenge["message"] = message or "请输入图形验证码"
            self.challenge = challenge
            self._answer = None
            self._answered.clear()
            self.condition.notify_all()
        if not self._answered.wait(CHALLENGE_TIMEOUT):
            with self.condition:
                self.challenge = None
            raise LoginCancelled("等待验证码超时")
        with self.condition:
            value = self._answer or ""
            self._answer = None
            if self._cancelled:
                raise LoginCancelled()
            return value

    def start(self):
        self.thread = threading.Thread(target=self.run, name="route-protocol-login-" + self.profile, daemon=True)
        self.thread.start()

    def run(self):
        try:
            if self.method == 'qr':
                result = cas_module.cas_qr_login(
                    self.server_url,
                    qr_callback=self._set_qr,
                    cancelled=lambda: self._cancelled,
                )
                if self._cancelled:
                    with self.condition:
                        self.status = "cancelled"
                        self.message = "登录已取消"
                        self.challenge = None
                    return
            else:
                result = cas_module.cas_login(
                    self.server_url,
                    self.username,
                    self._password,
                    captcha_callback=lambda image, suffix: self._ask("captcha", image=image, suffix=suffix),
                    dynamic_code_callback=lambda message: self._ask("dynamic_code", message=message or "请输入企业微信动态验证码"),
                )
        except LoginCancelled as exc:
            with self.condition:
                self.status = "cancelled"
                self.message = str(exc) or "登录已取消"
                self.challenge = None
            return
        except Exception as exc:
            with self.condition:
                self.status = "failed"
                self.message = _sanitize(type(exc).__name__ + ": " + str(exc), (self._password,))
                self.challenge = None
            return
        finally:
            self._password = None
        with self.condition:
            self.challenge = None
            self.trace = list(result.trace or [])
            if result.success:
                self.status = "success"
                self.message = "登录成功，凭证已加密保存"
                self.result = result
            else:
                self.status = "failed"
                self.message = _sanitize(result.error or "登录失败", (self._password,))
                self.result = result


def session_from_login(login_result, username):
    return {
        "token": login_result.token,
        "secret": login_result.secret,
        "sign": login_result.sign,
        "timestamp": login_result.timestamp,
        "web_view_time": login_result.web_view_time,
        "login_out_time": login_result.login_out_time,
        "xh": login_result.xh or username,
        "name": login_result.name or "",
        "username": username,
        "server_url": DEFAULT_SERVER_URL,
        "saved_at": int(time.time()),
    }

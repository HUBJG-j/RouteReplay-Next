"""Explicitly opted-in UI workflow. No account data is stored or logged."""
from pathlib import Path
import re
import select
import socket
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
import json

from fast_ui import snapshot as fast_snapshot

PACKAGE = "net.crigh.hzkjsport"
SPLASH = PACKAGE + "/net.crigh.cgsport.ui.activity.HzkjSplashActivity"


class FlowError(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def nodes(xml):
    if len(xml) > 2_000_000 or "<!DOCTYPE" in xml.upper():
        raise FlowError("AUTO_BAD_UI")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise FlowError("AUTO_BAD_UI") from exc
    parents = {child: parent for parent in root.iter() for child in parent}
    return root, parents


def find_control(xml, texts=(), ids=()):
    root, parents = nodes(xml)
    candidates = []
    for node in root.iter("node"):
        if node.get("package") != PACKAGE:
            continue
        text = node.get("text", "").strip()
        description = node.get("content-desc", "").strip()
        resource = node.get("resource-id", "")
        # Text-constrained selectors cannot fall back to an unrelated generic ID.
        matches = (text in texts or description in texts) if texts else resource in ids
        if not matches or node.get("enabled") != "true" or node.get("visible-to-user") == "false":
            continue
        control = node
        while control is not None and control.get("clickable") != "true":
            control = parents.get(control)
        if control is None or control.get("package") != PACKAGE or control.get("enabled") != "true":
            continue
        bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", control.get("bounds", ""))
        if not bounds:
            continue
        left, top, right, bottom = map(int, bounds.groups())
        if right <= left or bottom <= top:
            continue
        position = ((left+right)//2, (top+bottom)//2)
        if position not in candidates:
            candidates.append(position)
    if len(candidates) > 1:
        raise FlowError("AUTO_AMBIGUOUS_CONTROL")
    return candidates[0] if candidates else None


def ui_texts(xml):
    root, _parents = nodes(xml)
    return {n.get("text", "").strip() for n in root.iter("node") if n.get("package") == PACKAGE}


def running_page(xml):
    root, _parents = nodes(xml)
    ids = {n.get("resource-id") for n in root.iter("node")
           if n.get("package") == PACKAGE and n.get("visible-to-user") != "false"}
    if ids & {PACKAGE+":id/count_down_layout", PACKAGE+":id/tv_count_down"}:
        return False
    elapsed = False
    for node in root.iter("node"):
        if node.get("resource-id") in {PACKAGE+":id/tv_duration", PACKAGE+":id/tv_sport_time"}:
            value = node.get("text", "").strip()
            if re.fullmatch(r"\d{1,3}:\d{2}(?::\d{2})?", value):
                elapsed = any(int(part) for part in value.split(":"))
    return elapsed and PACKAGE+":id/btn_finish" in ids and "运动中" in ui_texts(xml)


class AdbUI:
    def __init__(self, adb, serial, invoke, ready_file=None, fast=False):
        self.adb, self.serial, self.invoke = adb, serial, invoke
        self.remote = "/data/local/tmp/route-replay-ui-"+uuid.uuid4().hex+".xml"
        self.fast = fast
        self.ready_file = ready_file
        self.bridge_metadata = None
        self.remote_used = False

    def command(self, *args, timeout=10):
        return self.invoke(self.adb, "-s", self.serial, *args, timeout=timeout)

    def snapshot(self):
        if self.fast:
            try:
                if self.bridge_metadata is None:
                    self.bridge_metadata = json.loads(Path(self.ready_file).read_text(encoding="ascii"))
                xml = fast_snapshot(self.bridge_metadata)
                root, _parents = nodes(xml)
                if root.get("fallback") == "accessibility":
                    raise ValueError("Virtual accessibility content needs the standard reader")
                return xml
            except (OSError, ValueError, KeyError, TypeError, FlowError):
                self.fast = False
                print("Fast UI unavailable for this workflow; using standard accessibility snapshots.", flush=True)
        self.remote_used = True
        # A failed dump can leave the previous screen on disk; never reuse it.
        self.command("shell", "rm", "-f", self.remote, timeout=4)
        self.command("shell", "uiautomator", "dump", "--compressed", self.remote, timeout=10)
        xml = self.command("exec-out", "cat", self.remote, timeout=4)
        nodes(xml)
        return xml

    def tap(self, position):
        self.command("shell", "input", "tap", str(position[0]), str(position[1]), timeout=4)

    def back(self):
        self.command("shell", "input", "keyevent", "4", timeout=4)

    def launch(self):
        self.command("shell", "am", "start", "-a", "android.intent.action.MAIN", "-c",
                     "android.intent.category.LAUNCHER", "-f", "0x10200000", "-n", SPLASH)

    def pid(self):
        try:
            ids = self.command("shell", "pidof", PACKAGE, timeout=4).split()
            if not ids or any(not value.isdigit() for value in ids):
                return ""
            if len(ids) == 1:
                return ids[0]
            table = self.command("shell", "ps", "-A", "-o", "PID,PPID", timeout=4)
            parents = dict(match.groups() for line in table.splitlines()
                           if (match := re.fullmatch(r"\s*(\d+)\s+(\d+)\s*", line)))
            roots = [pid for pid in ids if pid in parents and parents[pid] not in ids]
            return roots[0] if len(roots) == 1 else ""
        except subprocess.SubprocessError:
            return ""

    def close(self):
        if not self.remote_used:
            return
        try:
            self.command("shell", "rm", "-f", self.remote, timeout=4)
        except (OSError, subprocess.SubprocessError) as exc:
            print("Automation UI temporary-file cleanup incomplete: "+type(exc).__name__, flush=True)


class ExerciseFlow:
    def __init__(self, ui, progress, cancelled, ready_file, clock=time.monotonic, sleep=time.sleep, fast=False):
        self.ui, self.progress, self.cancelled = ui, progress, cancelled
        self.ready_file, self.clock, self.sleep = ready_file, clock, sleep
        self.started = False
        self.may_have_started = False
        self.finished = False
        self.confirm_clicked = False
        self.target_pid = None
        self.read_failures = 0
        self.preflight_complete = False
        self.start_deadline = None
        self.guide_backs = 0
        self.interval = .12 if fast else .5

    def check(self):
        if self.cancelled():
            raise FlowError("AUTO_CANCELLED")

    def require_compatibility(self):
        try:
            file = Path(self.ready_file) if self.ready_file else None
            if not file or time.time()-file.stat().st_mtime > 5:
                raise ValueError("not ready")
            content = file.read_text(encoding="ascii").strip()
            pid = str(json.loads(content)["pid"]) if content.startswith("{") else content
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise FlowError("AUTO_COMPAT_NOT_READY") from exc
        if not pid.isdigit() or self.ui.pid() != pid:
            raise FlowError("AUTO_COMPAT_NOT_READY")
        self.target_pid = pid

    def snapshot(self, phase):
        self.check()
        self.progress(phase)
        try:
            xml = self.ui.snapshot()
            texts = ui_texts(xml)
        except (OSError, subprocess.SubprocessError, FlowError) as exc:
            if isinstance(exc, FlowError) and exc.code != 'AUTO_BAD_UI':
                raise
            self.read_failures += 1
            if self.read_failures >= 3:
                raise FlowError("AUTO_UI_UNAVAILABLE") from exc
            print("Waiting for an accessible UI snapshot ("+str(self.read_failures)+"/3)", flush=True)
            return None
        self.read_failures = 0
        self.check()
        if texts & {"登录", "账号登录", "验证码登录"} or any('统一身份认证账号登录' in text for text in texts):
            raise FlowError("AUTO_LOGIN_REQUIRED")
        if any('数据无效' in text for text in texts):
            raise FlowError("AUTO_DATA_INVALID")
        if texts & {"无法提交", "提交失败", "定位失败", "运动距离不足", "运动时间不足"}:
            raise FlowError("AUTO_APP_REJECTED")
        if any('白名单' in text and '后台运行' in text for text in texts):
            # The sports app sometimes opens its WebView whitelist guide after a
            # relaunch. Dismiss it with BACK a bounded number of times; never
            # click inside the guide.
            if self.guide_backs < 2:
                self.guide_backs += 1
                self.check()
                self.progress(phase + '_DISMISS_GUIDE')
                back = getattr(self.ui, 'back', None)
                if back is not None:
                    back()
                    self.sleep(self.interval)
            return None
        return xml

    def wait_control(self, phase, deadline, texts=(), ids=()):
        while self.clock() < deadline:
            xml = self.snapshot(phase)
            position = find_control(xml, texts, ids) if xml is not None else None
            if position is not None:
                return position
            self.sleep(self.interval)
        raise FlowError("AUTO_TIMEOUT_"+phase)

    def tap_once(self, phase, deadline, texts=(), ids=()):
        position = self.wait_control(phase, deadline, texts, ids)
        self.check()
        self.ui.tap(position)

    def navigate(self, phase, deadline, source, target):
        """Retry navigation only while its exact source page remains visible."""
        attempts=0
        next_tap=0
        while self.clock()<deadline:
            xml=self.snapshot(phase)
            if xml is not None:
                if find_control(xml,texts=target) is not None:
                    return
                # Countdown/running/finish states must never cause a navigation retry.
                if find_control(xml,ids=(PACKAGE+':id/btn_finish',)) is not None:
                    raise FlowError('AUTO_UNEXPECTED_WORKOUT')
                position=find_control(xml,texts=source)
                if position is not None and self.clock()>=next_tap:
                    if attempts>=3:
                        raise FlowError('AUTO_NAVIGATION_STUCK_'+phase)
                    self.check()
                    self.require_compatibility()
                    self.ui.tap(position)
                    attempts+=1
                    self.progress(phase+'_CLICK_'+str(attempts))
                    next_tap=self.clock()+3
            self.sleep(self.interval)
        raise FlowError('AUTO_TIMEOUT_'+phase)

    def preflight(self):
        self.check()
        self.require_compatibility()
        self.start_deadline = self.clock()+180
        # If the app is already on its home page (normally true right after the
        # login step), do not relaunch the splash activity: a redundant relaunch
        # has been observed to open the app's WebView whitelist guide.
        probe = self.snapshot("OPEN_APP")
        if probe is not None:
            if find_control(probe, ids=(PACKAGE+":id/btn_finish",)) is not None:
                raise FlowError("AUTO_EXISTING_WORKOUT")
            if find_control(probe, texts=("开始锻炼",)) is not None:
                self.preflight_complete = True
                return
        self.progress("OPEN_APP")
        try:
            self.ui.launch()
        except (OSError, subprocess.SubprocessError) as exc:
            raise FlowError("AUTO_UI_UNAVAILABLE") from exc
        deadline = self.clock()+60
        # Check before any position changes or start clicks.
        while self.clock()<deadline:
            initial = self.snapshot("OPEN_APP")
            if initial is not None:
                if find_control(initial, ids=(PACKAGE+":id/btn_finish",)) is not None:
                    raise FlowError("AUTO_EXISTING_WORKOUT")
                if find_control(initial, texts=("开始锻炼",)) is not None:
                    self.preflight_complete = True
                    return
            self.sleep(self.interval)
        raise FlowError("AUTO_TIMEOUT_HOME")

    def start(self):
        if not self.preflight_complete:
            self.preflight()
        self.check()
        self.require_compatibility()
        deadline = self.start_deadline
        self.navigate("START_EXERCISE", deadline, ("开始锻炼",), ("开始课外锻炼",))
        self.navigate("EXTRACURRICULAR", deadline, ("开始课外锻炼",), ("自由运动",))
        self.navigate("FREE", deadline, ("自由运动",), ("跑步-男生", "跑步－男生", "跑步—男生"))
        position = self.wait_control("RUN_MALE", deadline, texts=("跑步-男生", "跑步－男生", "跑步—男生"))
        self.check()
        self.require_compatibility()
        self.may_have_started = True
        self.ui.tap(position)
        stable = 0
        while self.clock() < deadline:
            xml = self.snapshot("RUNNING")
            stable = stable+1 if xml is not None and running_page(xml) else 0
            if stable >= 2:
                self.require_compatibility()
                self.started = True
                return
            self.sleep(self.interval)
        raise FlowError("AUTO_TIMEOUT_RUNNING")

    def finish(self):
        if not self.started or self.confirm_clicked:
            raise FlowError("AUTO_FINISH_STATE")
        if self.ui.pid() != self.target_pid:
            raise FlowError("AUTO_TARGET_RESTARTED")
        deadline = self.clock()+90
        self.tap_once("STOP", deadline, ids=(PACKAGE+":id/btn_finish",))
        self.tap_once("CONFIRM_END", deadline, texts=("确认结束",))
        self.confirm_clicked = True
        # Never repeat the confirmation or claim that the backend accepted it.
        stable = 0
        while self.clock() < deadline:
            xml = self.snapshot("VERIFY_END")
            if xml is None:
                self.sleep(self.interval)
                continue
            root, _parents = nodes(xml)
            absent = find_control(xml, texts=("确认结束",)) is None and find_control(xml, ids=(PACKAGE+":id/btn_finish",)) is None
            ids = {n.get("resource-id") for n in root.iter("node") if n.get("package") == PACKAGE and n.get("visible-to-user") != "false"}
            ended = PACKAGE+":id/sport_detail_scrollView" in ids or bool(ui_texts(xml) & {"开始锻炼", "运动记录", "锻炼记录", "运动已结束", "提交成功"})
            stable = stable+1 if absent and ended else 0
            if stable >= 2:
                self.finished = True
                return
            self.sleep(self.interval)
        raise FlowError("AUTO_END_UNCONFIRMED")


def connection_cancelled(connection, stop_file):
    if stop_file and stop_file.exists():
        return True
    readable, _write, _error = select.select([connection], [], [], 0)
    return bool(readable and connection.recv(1, socket.MSG_PEEK) == b"")

"""Local, authenticated, read-only UI snapshots through the existing helper."""
import hmac
import json
import secrets
import socket
import socketserver
import threading


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


class UiBridge:
    def __init__(self, script, pid):
        self.script = script
        self.token = secrets.token_urlsafe(24)
        bridge = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.connection.settimeout(8)
                try:
                    raw = self.rfile.readline(512)
                    if not raw.endswith(b"\n"):
                        return
                    request = json.loads(raw)
                    if not hmac.compare_digest(str(request.get("token", "")), bridge.token):
                        response = {"ok": False, "error": "unauthorized"}
                    elif request.get("command") != "snapshot":
                        response = {"ok": False, "error": "unsupported"}
                    else:
                        xml = bridge.script.exports_sync.ui_snapshot()
                        response = {"ok": True, "xml": xml}
                    self.wfile.write((json.dumps(response,ensure_ascii=True)+"\n").encode("ascii"))
                except (OSError, ValueError):
                    pass
                except Exception:
                    try:
                        self.wfile.write(b'{"ok":false,"error":"snapshot_unavailable"}\n')
                    except OSError:
                        pass

        self.server = _Server(("127.0.0.1", 0), Handler)
        self.metadata = {"pid": str(pid), "ui_port": self.server.server_address[1], "ui_token": self.token}
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def snapshot(metadata):
    port = int(metadata["ui_port"])
    if not 1 <= port <= 65535:
        raise ValueError("Invalid local snapshot port")
    request = {"command": "snapshot", "token": metadata["ui_token"]}
    with socket.create_connection(("127.0.0.1", port), timeout=3) as connection:
        connection.settimeout(5)
        connection.sendall((json.dumps(request)+"\n").encode("ascii"))
        with connection.makefile("rb") as stream:
            raw = stream.readline(2_000_001)
    if len(raw) > 2_000_000 or not raw.endswith(b"\n"):
        raise ValueError("Invalid snapshot response")
    response = json.loads(raw)
    if not response.get("ok") or not isinstance(response.get("xml"), str):
        raise ValueError("Fast snapshot unavailable")
    return response["xml"]

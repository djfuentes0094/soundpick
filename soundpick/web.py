"""Local web UI: `soundpick ui`. Standard library only."""
from __future__ import annotations

import base64
import hmac
import json
import mimetypes
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .engine import SoundPick
from .web_page import PAGE

mimetypes.add_type("audio/ogg", ".ogg")
mimetypes.add_type("audio/flac", ".flac")


def make_server(engine: SoundPick, host: str = "127.0.0.1", port: int = 8765,
                password: str | None = None, hosted: bool | None = None) -> ThreadingHTTPServer:
    """password: require it (any username) via the browser's login prompt.
    hosted: web-hosted mode (e.g. Render): chosen sounds are downloaded, not saved to a project."""
    lock = threading.Lock()
    password = password if password is not None else os.environ.get("SOUNDPICK_PASSWORD") or None
    if hosted is None:
        hosted = os.environ.get("SOUNDPICK_HOSTED", "").lower() in ("1", "true", "yes")
    page = PAGE.replace("const HOSTED=false", f"const HOSTED={'true' if hosted else 'false'}").encode()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        # ---- helpers
        def _json(self, obj, status=200):
            data = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _file(self, path: Path, download: bool = False):
            if not path.exists():
                return self._json({"error": "audio file not found"}, 404)
            size = path.stat().st_size
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            start, end, status = 0, size - 1, 200
            m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start, end = max(size - int(m.group(2)), 0), size - 1
                end = min(end, size - 1)
                status = 206
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    left -= len(chunk)

        def _authed(self) -> bool:
            if not password:
                return True
            h = self.headers.get("Authorization", "")
            if h.startswith("Basic "):
                try:
                    _, _, given = base64.b64decode(h[6:]).decode().partition(":")
                    if hmac.compare_digest(given.encode(), password.encode()):
                        return True
                except Exception:
                    pass
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="soundpick"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False

        # ---- routes
        def do_GET(self):
            path = unquote(urlparse(self.path).path)
            if path == "/healthz":
                return self._json({"ok": True})
            if not self._authed():
                return
            try:
                if path == "/":
                    data = page
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                elif path == "/api/manifest":
                    self._json(engine.manifest())
                elif path.startswith("/audio/s/"):
                    _, _, _, sid, sound_id = path.split("/", 4)
                    self._file(engine.session_audio_path(sid, sound_id))
                elif path.startswith("/audio/m/"):
                    _, _, _, name, n = path.split("/", 4)
                    self._file(engine.manifest_audio_path(name, int(n)))
                elif path.startswith("/download/"):
                    name = path.split("/", 2)[2]
                    self._file(engine.manifest_audio_path(name, -1), download=True)
                else:
                    self._json({"error": "not found"}, 404)
            except Exception as e:
                self._json({"error": str(e)}, 400)

        def do_POST(self):
            if not self._authed():
                return
            try:
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                path = urlparse(self.path).path
                with lock:
                    if path == "/api/find":
                        s = engine.find(body["text"], body.get("kind") or "auto", body.get("loop"))
                        out = s.view()
                    elif path == "/api/next":
                        out = engine.next_option(body["session"])
                    elif path == "/api/refine":
                        out = engine.refine(body["session"], body["text"])
                    elif path == "/api/accept":
                        out = engine.accept(body["session"], body.get("name"), int(body.get("choice", 0)))
                    elif path == "/api/swap":
                        out = engine.swap(body["name"], int(body.get("to", 0)))
                    else:
                        return self._json({"error": "not found"}, 404)
                self._json(out)
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"}, 400)

    return ThreadingHTTPServer((host, port), H)


def _lan_ip() -> str | None:
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except Exception:
        return None


def serve(engine: SoundPick, host="127.0.0.1", port=8765, open_browser=True):
    srv = make_server(engine, host, port)
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{port}"
    print(f"soundpick UI running at {url}  (Ctrl+C to stop)", flush=True)
    if host in ("0.0.0.0", ""):
        ip = _lan_ip()
        if ip:
            print(f"on your phone (same Wi-Fi): http://{ip}:{port}", flush=True)
        if not os.environ.get("SOUNDPICK_PASSWORD"):
            print("warning: reachable from other devices with no password; "
                  "set SOUNDPICK_PASSWORD to require one", flush=True)
    if open_browser:
        import webbrowser
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass

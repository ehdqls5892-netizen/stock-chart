"""코인봇 전용 휴대폰 앱 서버 (주식 로봇 앱과 별개 주소·별개 화면).
127.0.0.1:8788 에서만 열고, 휴대폰은 Tailscale(내 기기끼리 사설망)로 접속. PIN(COIN_PIN) 있으면 확인."""
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import lab, notify, trader, update
from .config import PORT, ROOT, version

APP = ROOT / "app"
CT = {".html": "text/html; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
      ".js": "text/javascript", ".png": "image/png", ".webmanifest": "application/manifest+json"}


def make_handler(T, L=None):
    pin = os.getenv("COIN_PIN", "").strip()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _ok_pin(self):
            return not pin or hmac.compare_digest(self.headers.get("X-Pin", ""), pin)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                return self._send(200, (APP / "index.html").read_bytes(), CT[".html"])
            if path.startswith("/app/"):
                f = (APP / path[5:]).resolve()
                if APP.resolve() in f.parents and f.exists():
                    return self._send(200, f.read_bytes(), CT.get(f.suffix, "application/octet-stream"))
                return self._send(404, {"err": "없음"})
            if path == "/api/ping":
                return self._send(200, {"pin": bool(pin)})
            if not self._ok_pin():
                return self._send(401, {"err": "PIN"})
            if path == "/api/state":
                return self._send(200, dict(trader.summary(T), ver=version(), now=int(time.time())))
            if path == "/api/trades":
                return self._send(200, trader.load(3650)[::-1][:300])
            if path == "/api/equity":
                return self._send(200, trader.equity_hist(365))
            if path == "/api/lab":
                return self._send(200, dict(on=L is not None, rows=lab.table(30)))
            if path == "/api/feed":
                return self._send(200, list(notify.FEED)[:80])
            if path == "/api/update":
                return self._send(200, dict(ver=version(), latest=update.latest(), state=update.STATE))
            return self._send(404, {"err": "없음"})

        def do_POST(self):
            if not self._ok_pin():
                return self._send(401, {"err": "PIN"})
            path = self.path.split("?")[0]
            if path == "/api/pause":
                T.set_paused(True); return self._send(200, {"ok": True})
            if path == "/api/resume":
                T.set_paused(False); return self._send(200, {"ok": True})
            if path == "/api/update":
                return self._send(200, update.start(T.notify))
            return self._send(404, {"err": "없음"})
    return H


def serve(T, L=None, host="127.0.0.1", port=PORT):
    srv = ThreadingHTTPServer((host, port), make_handler(T, L))
    print(f"코인봇 앱: http://{host}:{port}", flush=True)
    srv.serve_forever()

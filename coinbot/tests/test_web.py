"""코인봇 앱 서버 점검: 화면·API·PIN·멈춤 (인터넷 안 씀)."""
import json
import os
import tempfile
import threading
import urllib.request
from http.server import ThreadingHTTPServer

os.environ["COIN_DATA"] = tempfile.mkdtemp()
os.environ["COIN_PIN"] = "1234"
from engine import trader as CT, web  # noqa: E402


def req(port, path, method="GET", pin="1234"):
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers={"X-Pin": pin})
    try:
        with urllib.request.urlopen(r, timeout=5) as x:
            return x.status, x.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def run():
    T = CT.Trader(notify=lambda t: None, get=lambda *a, **k: [])
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.make_handler(T, None))
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c, b = req(port, "/")
    assert c == 200 and "코인봇" in b.decode() and "연습 계좌" in b.decode()
    for f in ("icon.svg", "manifest.webmanifest", "icon-180.png"):
        assert req(port, "/app/" + f)[0] == 200, f
    assert req(port, "/app/../engine/web.py")[0] == 404, "앱 폴더 밖 파일은 안 보여줌"
    assert req(port, "/api/state", pin="0000")[0] == 401, "PIN 틀리면 막음"
    c, b = req(port, "/api/state")
    s = json.loads(b)
    assert c == 200 and s["eq"] == CT.START_KRW and set(s["sleeves"]) == {"A", "B", "C"} and s["paused"] is False
    for p in ("/api/trades", "/api/equity", "/api/lab", "/api/feed"):
        assert req(port, p)[0] == 200, p
    assert req(port, "/api/pause", "POST")[0] == 200 and json.loads(req(port, "/api/state")[1])["paused"] is True
    assert req(port, "/api/resume", "POST")[0] == 200 and json.loads(req(port, "/api/state")[1])["paused"] is False
    srv.shutdown()
    print("✅ 코인봇 앱 서버 시험 통과")


if __name__ == "__main__":
    run()

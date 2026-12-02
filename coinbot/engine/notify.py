"""알림: 코인봇 전용 텔레그램 봇(COIN_TG_TOKEN·COIN_TG_CHAT). 없으면 알림 없이 앱에만 기록.
주식 로봇 텔레그램과 같은 토큰을 넣었다면(COIN_TG_SHARED=1) 보내기만 하고 명령은 안 받음 (두 프로그램이 같은 봇 명령을 서로 가로채지 않게)."""
import collections
import os
import threading
import time

import requests

FEED = collections.deque(maxlen=200)      # 앱 '알림' 탭용 최근 알림


def _tok():
    return os.getenv("COIN_TG_TOKEN", "").strip(), os.getenv("COIN_TG_CHAT", "").strip()


def send(text: str):
    FEED.appendleft(dict(t=int(time.time()), text=text))
    t, c = _tok()
    if not (t and c):
        return
    try:
        requests.post(f"https://api.telegram.org/bot{t}/sendMessage", json={"chat_id": c, "text": "🪙 " + text}, timeout=15)
    except Exception:
        pass


def poll_commands(handler):
    """전용 봇일 때만: '상태' · '성적' · '멈춤' · '재개' 명령 받기."""
    t, c = _tok()
    if not (t and c) or os.getenv("COIN_TG_SHARED") == "1":
        return

    def run():
        off = None
        while True:
            try:
                r = requests.get(f"https://api.telegram.org/bot{t}/getUpdates", params={"timeout": 50, "offset": off}, timeout=60).json()
                for u in r.get("result", []):
                    off = u["update_id"] + 1
                    m = u.get("message") or {}
                    if str((m.get("chat") or {}).get("id")) != c:
                        continue
                    out = handler((m.get("text") or "").strip())
                    if out:
                        requests.post(f"https://api.telegram.org/bot{t}/sendMessage", json={"chat_id": c, "text": out}, timeout=15)
            except Exception:
                time.sleep(10)
    threading.Thread(target=run, daemon=True).start()

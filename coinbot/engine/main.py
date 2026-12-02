"""코인봇 시작: python -m engine.main  (coinbot 폴더에서)
엔진(매매 판단) + 초단타 실험실 + 전용 앱 서버 + 전용 텔레그램. 주식 로봇과 따로 돌아감."""
import os
import threading

from . import lab, notify, trader, web
from .config import cfg, load_env


def handle(T):
    def h(text):
        t = text.replace(" ", "")
        if t in ("상태", "/start", "/status", "코인"):
            return T.status()
        if t.startswith("성적"):
            return trader.report(30 if "30" in t else 7)
        if t == "멈춤":
            T.set_paused(True); return None
        if t == "재개":
            T.set_paused(False); return None
        if t.startswith("실험실"):
            return lab.report(30 if "30" in t else 7)
        return "명령: 상태 · 성적 · 성적30 · 멈춤 · 재개 · 실험실"
    return h


def main():
    load_env()
    c = cfg()
    T = trader.Trader(notify.send)
    threading.Thread(target=T.loop, daemon=True).start()
    L = lab.start(notify.send) if (c.get("lab") or {}).get("enabled", True) else None
    notify.poll_commands(handle(T))
    notify.send("코인봇 켜짐 (연습 계좌 · 실제 주문 없음)")
    web.serve(T, L, host=os.getenv("COIN_HOST", "127.0.0.1"))


if __name__ == "__main__":
    main()

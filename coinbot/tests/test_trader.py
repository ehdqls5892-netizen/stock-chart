"""코인봇 엔진 점검: 가짜 업비트 시세로 찾기→위험검사→사기→팔기 흐름 (인터넷 안 씀)."""
import datetime as dt
import os
import tempfile
from pathlib import Path

os.environ["COIN_DATA"] = tempfile.mkdtemp()
from engine import market as MK  # noqa: E402
from engine import trader as CT  # noqa: E402


def mk_days(n, start=100.0, step=0.0, last=None):
    today = dt.datetime.now(dt.timezone.utc).date()
    out = []
    px = start
    for k in range(n, 0, -1):
        d = today - dt.timedelta(days=k)
        px += step
        out.append(dict(candle_date_time_utc=f"{d}T00:00:00", opening_price=px, high_price=px * 1.01, low_price=px * 0.99,
                        trade_price=px, candle_acc_trade_price=1e10))
    if last:
        out[-1].update(last)
    out.append(dict(candle_date_time_utc=f"{today}T00:00:00", opening_price=px, high_price=px, low_price=px, trade_price=px,
                    candle_acc_trade_price=1e9))           # 오늘 진행 중 봉 (무시돼야 함)
    return list(reversed(out))


class Fake:
    def __init__(self):
        self.px = {"BTC": 200.0, "ETH": 50.0, "AAA": 120.0, "BBB": 10.0, "USDT": 1400}
        self.days = {"BTC": mk_days(150, 100, 1), "ETH": mk_days(150, 100, -1), "BBB": mk_days(150, 10, 0),
                     # AAA: 20일 신고가 + 거래량 3배로 마감
                     "AAA": mk_days(150, 100, 0, last=dict(trade_price=115, high_price=116, low_price=101, candle_acc_trade_price=3e10))}

    def __call__(self, path, **p):
        if path == "/market/all":
            return [{"market": f"KRW-{c}", "market_event": {"warning": False}} for c in self.px]
        if path == "/ticker":
            return [{"market": m, "trade_price": self.px[m[4:]], "acc_trade_price_24h": 5e9} for m in p["markets"].split(",")]
        if path == "/candles/days":
            return self.days[p["market"][4:]]
        if path == "/candles/minutes/60":
            return []
        raise AssertionError(path)


def run():
    with tempfile.TemporaryDirectory() as d:
        msgs = []
        f = Fake()
        t = CT.Trader(notify=msgs.append, get=f, book=CT.Book(Path(d) / "s.json"))
        CT.time.sleep = lambda s: None
        assert t.vet is None and t.b.s['paused'] is False
        info = t.daily()
        pos = t.b.s["pos"]
        assert "USDT" not in t.uni, "스테이블코인 제외"
        assert info["btc_up"] is True
        assert "A:BTC" in pos and "A:ETH" not in pos, "BTC 50일선 위 → 보유, ETH 아래 → 안 삼"
        assert info["hits"] == ["AAA"] and "B:AAA" in pos, info
        assert abs(pos["B:AAA"]["cost"] / (CT.START_KRW * 0.4 / 8) - 1) < 0.005, pos["B:AAA"]["cost"]
        assert abs(pos["A:BTC"]["cost"] - CT.START_KRW * 0.2) < 1
        # 물타기 금지: 다시 돌려도 같은 칸에 추가 매수 없음
        t.daily()
        assert len([k for k in t.b.s["pos"] if k == "B:AAA"]) == 1 and abs(t.b.s["pos"]["B:AAA"]["cost"] / (CT.START_KRW * 0.05) - 1) < 0.005
        # 들어간 날엔 전일 저가 깨도 안 팖 (다음날부터)
        f.px["AAA"] = 90.0
        t.watch()
        assert "B:AAA" in t.b.s["pos"], "들어간 날은 안 팖"
        # 다음날로 넘어간 것처럼: 진입 시각을 어제로, 기준일을 오늘 이전으로
        p = t.b.s["pos"]["B:AAA"]
        p["t"] -= 86400; p["ref_d"] = dt.datetime.fromtimestamp(p["t"], dt.timezone.utc).strftime("%Y-%m-%d"); p["ref_low"] = 101
        t.watch()
        assert "B:AAA" not in t.b.s["pos"], "전일 저가 이탈 → 팖"
        tr = CT.load(30)
        assert tr and tr[-1]["coin"] == "AAA" and tr[-1]["ret"] < 0
        # 급락 반등 칸: 손절 −5%
        t.px["BBB"] = 10.0
        t._buy("C", "BBB", "시험")
        f.px["BBB"] = 9.4
        t.watch()
        assert "C:BBB" not in t.b.s["pos"], "C 손절"
        # 하루 손실 한도: 평가금 크게 줄면 B/C 새로 안 삼
        t.b.s["day"]["eq0"] = t.b.equity(t.px) * 1.2
        assert t.gate("B") == 0 and any("오늘은 새로 안" in m for m in msgs)
        # 신호 함수
        hc = [dict(t=f"x{i}", o=100, h=101, l=99, c=100) for i in range(24)] + [dict(t="y", o=80, h=84.5, l=79, c=84)]
        assert CT.c2_signal(hc), "−16% 급락 뒤 강한 양봉"
        hc[-1]["c"] = 81
        assert not CT.c2_signal(hc), "꼬리만 긴 양봉은 아님"
        # 급락 반등 + 펀딩비 과열이면 안 삼
        t.uni = ["BBB"]; t.b.s["day"]["eq0"] = t.b.equity(t.px)
        f.hours = hc[:-1] + [dict(t="y", o=80, h=84.5, l=79, c=84)]
        t.funding = lambda c: 0.0005
        orig = MK.hour_candles; MK.hour_candles = lambda g, c, n=26: f.hours
        t.hourly()
        assert "C:BBB" not in t.b.s["pos"] and any("펀딩비" in m for m in msgs)
        t.funding = lambda c: -0.0001
        t.hourly()
        assert "C:BBB" in t.b.s["pos"], "펀딩비 낮으면 삼"
        MK.hour_candles = orig
        s = t.status()
        assert "연습 계좌" in s
        # 멈춤: 새 매수 안 함, 팔기는 계속
        t.set_paused(True)
        assert t.gate("B") == 0 and t.gate("A") == 0
        t.set_paused(False)
        # 레이더·앱 요약
        r = t.b.s["radar"]
        assert r["btc_up"] is True and r["trend"]["BTC"]["up"] and r["hits"][0]["coin"] == "AAA", r
        t.snapshot()
        sm = CT.summary(t)
        assert sm["sleeves"]["C"]["used"] == 1 and sm["all"]["n"] >= 2 and CT.equity_hist()
        assert any(p["coin"] == "BBB" and p["stop"] for p in sm["pos"])
        print("코인 자동매매 점검 통과 ✅", len(msgs), "개 알림")


if __name__ == "__main__":
    run()

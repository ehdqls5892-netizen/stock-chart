"""초단타 실험실 (실제 돈·주문 없음).
1분봉 2년 시험에선 수수료 0으로 쳐도 방향을 못 맞혔음 → 실제 흐름에서도 그런지 확인하려고 계속 기록만 함.

업비트 공개 시세(키 필요 없음)를 1~2초마다 받아, 순수 차트·체결 흐름만 보는 빠른 방식 4가지를
롱(오를 쪽)·숏(내릴 쪽) 양쪽으로 '샀다고 치고' 기록해요. 과거 통계 없이 지금 실제 흐름에서 통하는지 보는 용도.

방식
  S1 돌파+매수세   : 5분 고점(저점) 돌파 + 최근 60초 시장가 매수(매도) 비중 65%↑ + 거래량 3배 → 롱(숏)
  S2 평균단가 회복 : 15분 평균단가(VWAP)를 위로(아래로) 뚫고 30초 순매수(순매도) 늘어남 → 롱(숏)
  S3 급락 되돌림   : 60초 안에 -1.2% 급락 뒤 10초 매수세 돌아섬 → 롱 / 급등 뒤 매도세 → 숏
  S4 호가 쏠림     : 매수 호가 잔량이 매도의 3배↑(또는 1/3↓)로 3번 연속 + 가격 따라 움직임 → 롱(숏)
비용: 수수료 0.05%×2 + 미끄러짐 0.02%×2 = 왕복 0.14% 를 빼고 기록 (숏은 선물 거래소 기준, 업비트 현물은 숏 불가).
한 번에 100만원 넣었다고 치고 원화 손익도 적음.
"""
import datetime as dt
import json
import threading
import time
from collections import deque
from pathlib import Path

import requests

from .config import data_dir
MARKETS = ["KRW-BTC", "KRW-ETH", "KRW-XRP", "KRW-SOL", "KRW-DOGE"]
COST = 0.0014
NOTIONAL = 1_000_000
API = "https://api.upbit.com/v1"
RULES = {   # 익절, 손절, 추적 시작, 추적 폭, 최대 보유 초
    "S1": dict(tp=0.006, sl=0.003, trail_from=0.003, trail=0.003, hold=600),
    "S2": dict(tp=0.004, sl=0.0025, trail_from=None, trail=None, hold=300),
    "S3": dict(tp=0.008, sl=0.005, trail_from=0.004, trail=0.004, hold=600),
    "S4": dict(tp=0.0025, sl=0.0015, trail_from=None, trail=None, hold=120),
}
NAMES = {"S1": "돌파+매수세", "S2": "평균단가 회복", "S3": "급락 되돌림", "S4": "호가 쏠림"}


def log_dir() -> Path:
    d = data_dir() / "lab"
    d.mkdir(parents=True, exist_ok=True)
    return d


class Mkt:
    """한 코인의 최근 15분 체결(초 단위로 묶음)과 호가."""

    def __init__(self, code):
        self.code = code
        self.sec = deque()            # (초, 시가, 고가, 저가, 종가, 거래대금, 매수 거래대금)
        self.seen = deque(maxlen=3000)
        self.seen_set = set()
        self.ob = deque(maxlen=10)     # 매수잔량/매도잔량
        self.last = None

    def add_ticks(self, ticks):
        for t in sorted(ticks, key=lambda x: x.get("sequential_id", 0)):
            sid = t.get("sequential_id")
            if sid in self.seen_set:
                continue
            if len(self.seen) == self.seen.maxlen:
                self.seen_set.discard(self.seen[0])
            self.seen.append(sid)
            self.seen_set.add(sid)
            s = int(t["timestamp"] // 1000)
            p = float(t["trade_price"])
            amt = p * float(t["trade_volume"])
            buy = amt if t.get("ask_bid") == "BID" else 0.0
            if self.sec and self.sec[-1][0] == s:
                a = self.sec[-1]
                self.sec[-1] = (s, a[1], max(a[2], p), min(a[3], p), p, a[5] + amt, a[6] + buy)
            elif not self.sec or s > self.sec[-1][0]:
                self.sec.append((s, p, p, p, p, amt, buy))
            self.last = p
        cut = (self.sec[-1][0] if self.sec else 0) - 900
        while self.sec and self.sec[0][0] < cut:
            self.sec.popleft()

    def win(self, secs, end_off=0):
        if not self.sec:
            return []
        now = self.sec[-1][0]
        return [b for b in self.sec if now - secs - end_off < b[0] <= now - end_off]


def signals(m: Mkt) -> list:
    """지금 흐름에서 나온 신호들 → [(방식, 'L'|'S')]."""
    out = []
    if len(m.sec) < 120 or m.last is None:
        return out
    p = m.last
    w60, w10, w30 = m.win(60), m.win(10), m.win(30)
    allv = list(m.sec)
    amt60 = sum(b[5] for b in w60) or 1e-9
    buy60 = sum(b[6] for b in w60) / amt60
    span = max(1, (allv[-1][0] - allv[0][0]) / 60)
    avg60 = sum(b[5] for b in allv) / span
    prev5 = m.win(300, 10)
    if prev5:
        hi5, lo5 = max(b[2] for b in prev5), min(b[3] for b in prev5)
        if p > hi5 and buy60 >= 0.65 and amt60 >= 3 * avg60:
            out.append(("S1", "L"))
        if p < lo5 and buy60 <= 0.35 and amt60 >= 3 * avg60:
            out.append(("S1", "S"))
    tot = sum(b[5] for b in allv) or 1e-9
    vwap = sum((b[2] + b[3] + b[4]) / 3 * b[5] for b in allv) / tot
    before = m.win(20, 10)
    cvd30 = sum(2 * b[6] - b[5] for b in w30)
    cvd_prev = sum(2 * b[6] - b[5] for b in m.win(30, 30))
    if before and all(b[4] < vwap for b in before) and p > vwap and cvd30 > 0 and cvd30 > cvd_prev:
        out.append(("S2", "L"))
    if before and all(b[4] > vwap for b in before) and p < vwap and cvd30 < 0 and cvd30 < cvd_prev:
        out.append(("S2", "S"))
    if w60 and w10:
        o60 = w60[0][1]
        lo60, hi60 = min(b[3] for b in w60), max(b[2] for b in w60)
        a10 = sum(b[5] for b in w10) or 1e-9
        b10 = sum(b[6] for b in w10) / a10
        if lo60 / o60 - 1 <= -0.012 and b10 >= 0.6 and p >= lo60 * 1.0015:
            out.append(("S3", "L"))
        if hi60 / o60 - 1 >= 0.012 and b10 <= 0.4 and p <= hi60 * 0.9985:
            out.append(("S3", "S"))
    if len(m.ob) >= 3 and w10:
        r = list(m.ob)[-3:]
        if all(x >= 3 for x in r) and w10[-1][4] > w10[0][1]:
            out.append(("S4", "L"))
        if all(x <= 1 / 3 for x in r) and w10[-1][4] < w10[0][1]:
            out.append(("S4", "S"))
    return out


class Paper:
    def __init__(self, notify=None, get=None):
        self.notify = notify or (lambda t: None)
        self.get = get or (lambda url, params: requests.get(url, params=params, timeout=5).json())
        self.mk = {c: Mkt(c) for c in MARKETS}
        self.pos = {}          # (코인, 방식) → dict
        self.cool = {}         # (코인, 방식) → 다시 들어갈 수 있는 시각
        self.fail = 0
        self.last_daily = None

    def poll(self):
        for c in MARKETS:
            ticks = self.get(f"{API}/trades/ticks", {"market": c, "count": 100})
            if isinstance(ticks, list):
                self.mk[c].add_ticks(ticks)
        ob = self.get(f"{API}/orderbook", {"markets": ",".join(MARKETS)})
        if isinstance(ob, list):
            for o in ob:
                units = (o.get("orderbook_units") or [])[:5]
                bid = sum(float(u["bid_size"]) for u in units)
                ask = sum(float(u["ask_size"]) for u in units) or 1e-9
                if o.get("market") in self.mk:
                    self.mk[o["market"]].ob.append(bid / ask)

    def step(self, now_s=None):
        now_s = now_s or time.time()
        for c, m in self.mk.items():
            p = m.last
            if p is None:
                continue
            for key in [k for k in self.pos if k[0] == c]:
                self.manage(key, p, now_s)
            for st, side in signals(m):
                key = (c, st)
                if key in self.pos or self.cool.get(key, 0) > now_s:
                    continue
                self.pos[key] = dict(side=side, e=p, t0=now_s, pk=0.0)

    def manage(self, key, p, now_s):
        x = self.pos[key]
        R = RULES[key[1]]
        g = (p / x["e"] - 1) * (1 if x["side"] == "L" else -1)
        x["pk"] = max(x["pk"], g)
        stop = -R["sl"]
        if R["trail_from"] and x["pk"] >= R["trail_from"]:
            stop = max(stop, x["pk"] - R["trail"])
        why = None
        if g >= R["tp"]:
            why, g = "익절", R["tp"]
        elif g <= stop:
            why, g = ("추적" if stop > -R["sl"] else "손절"), stop
        elif now_s - x["t0"] >= R["hold"]:
            why = "시간"
        if why:
            r = g - COST
            rec = dict(t0=dt.datetime.fromtimestamp(x["t0"]).isoformat(timespec="seconds"), sec=int(now_s - x["t0"]), coin=key[0][4:],
                       st=key[1], side=x["side"], e=x["e"], x=round(x["e"] * (1 + g * (1 if x["side"] == "L" else -1)), 4),
                       ret=round(r * 100, 3), krw=round(NOTIONAL * r), why=why)
            with (log_dir() / f"trades-{dt.date.today().isoformat()}.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            del self.pos[key]
            self.cool[key] = now_s + 30

    def loop(self):
        while True:
            try:
                self.poll()
                self.step()
                self.fail = 0
            except Exception as e:
                self.fail += 1
                if self.fail in (30, 600):
                    self.notify(f"초단타 실험실: 업비트 시세를 못 받고 있어요 ({type(e).__name__})")
            time.sleep(2)


def load(days=30) -> list:
    out = []
    d0 = dt.date.today() - dt.timedelta(days=days - 1)
    for f in sorted(log_dir().glob("trades-*.jsonl")):
        if f.stem[7:] >= d0.isoformat():
            out += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    return out


def report(days=7) -> str:
    T = load(days)
    if not T:
        return f"초단타 실험실 (최근 {days}일): 아직 거래 없음"
    L = [f"초단타 실험실 (최근 {days}일 · 실제 주문 없음 · 한 번 100만원 기준 · 비용 왕복 0.14% 뺌)"]

    def line(rs, label):
        n = len(rs)
        w = sum(1 for r in rs if r["ret"] > 0)
        gp = sum(r["krw"] for r in rs if r["krw"] > 0)
        gl = -sum(r["krw"] for r in rs if r["krw"] < 0)
        return (f"{'✅' if sum(r['krw'] for r in rs) > 0 and n >= 30 else ('🔸' if sum(r['krw'] for r in rs) > 0 else '❌')} {label}: {n}건 승률 {w / n * 100:.0f}% "
                f"평균 {sum(r['ret'] for r in rs) / n:+.3f}% 합계 {sum(r['krw'] for r in rs):+,}원 이익/손실 {gp / gl if gl else 9:.2f}")
    L.append(line(T, "전체"))
    for st in ("S1", "S2", "S3", "S4"):
        for sd, nm in (("L", "롱"), ("S", "숏")):
            rs = [r for r in T if r["st"] == st and r["side"] == sd]
            if rs:
                L.append(line(rs, f"{NAMES[st]} {nm}"))
    L.append("✅ = 30건 넘고 플러스 · 🔸 = 플러스지만 건수 적음 · 숏은 업비트에선 못 하고 선물 거래소 필요")
    return "\n".join(L)


def table(days=30) -> list:
    """앱용: 방식×방향별 성적."""
    T = load(days); out = []
    for st in ("S1", "S2", "S3", "S4"):
        for sd, nm in (("L", "롱"), ("S", "숏")):
            rs = [r for r in T if r["st"] == st and r["side"] == sd]
            if rs:
                out.append(dict(name=f"{NAMES[st]} {nm}", n=len(rs), win=round(sum(r["ret"] > 0 for r in rs) / len(rs) * 100),
                                avg=round(sum(r["ret"] for r in rs) / len(rs), 3), krw=sum(r["krw"] for r in rs)))
    return out


def start(notify=None):
    p = Paper(notify)
    threading.Thread(target=p.loop, daemon=True).start()
    return p

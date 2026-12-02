"""코인 자동매매 엔진 (연습 계좌 · 실제 주문 없음). 업비트 원화 공개 시세로 '샀다고 치고' 굴림.

8년 자료(2019~2026, 40개 코인)로 '고치는 기간 2019~22 / 확인 기간 2023~' 둘 다 통과한 방식만 씀.
역할:  ① 찾기 → ② 위험 검사 → ③ 사기 (+ AI 확인 기록) → ④ 팔기

바구니 (계좌 비중)
  A 큰 코인 추세 40% : BTC·ETH 각 20%. 전날 종가가 50일 평균 위면 보유, 아래면 현금 (하락장 피하기 = 숏 대신)
  B CIS 돌파      40% : 20일 신고가 + 거래량 1.5배 + BTC 50일선 위 → 사고, 전일 저가 깨면 즉시 팖. 8칸, 물타기 없음
  C 급락 반등      20% : 1시간봉 24시간 −15% 급락 뒤 강한 양봉 → 사고, 손절 −5% · 최대 24시간. 5칸.
                         바이낸스 선물 펀딩비 0.03%↑(롱 쏠림)이면 안 삼
위험 관리: 하루 −6%면 그날 새로 안 삼 · 고점 대비 −25%면 새 진입 절반 · 유의/스테이블/거래 적은/상장 4달 미만 코인 제외
비용: 수수료 0.05% + 미끄러짐 0.05% (한쪽).
"""
import datetime as dt
import json
import threading
import time

from . import ai, market
from .config import data_dir

START_KRW = 10_000_000
FEE = 0.0005
SLIP = 0.0005
W = {"A": 0.40, "B": 0.40, "C": 0.20}
SLOTS = {"B": 8, "C": 5}
A_COINS = ["BTC", "ETH"]
UNIVERSE_N = 40
MIN_AGE = 120
DAY_LOSS_STOP = 0.06
DD_HALF = 0.25
C2_DROP, C2_TOP, C2_STOP, C2_HOLD = -0.15, 0.7, 0.05, 24 * 3600
C2_FUND_MAX = 0.0003
B_BREAK, B_VOL = 20, 1.5
A_MA = 50
NAME = {"A": "큰코인 추세", "B": "CIS 돌파", "C": "급락 반등"}
KST = dt.timezone(dt.timedelta(hours=9))


def cis_signal(dc):
    """마지막 완성 일봉이 20일 신고가 + 거래량 1.5배?"""
    if len(dc) < B_BREAK + 1:
        return False
    last = dc[-1]; prev = dc[-B_BREAK - 1:-1]
    vma = sum(x["v"] for x in dc[-20:]) / 20
    return last["c"] > max(x["h"] for x in prev) and last["v"] > B_VOL * vma


def ma(dc, n=A_MA):
    return sum(x["c"] for x in dc[-n:]) / n if len(dc) >= n else None


def above_ma(dc, n=A_MA):
    m = ma(dc, n)
    return None if m is None else dc[-1]["c"] > m


def c2_signal(hc):
    if len(hc) < 25:
        return False
    x = hc[-1]; base = hc[-25]["c"]
    rg = x["h"] - x["l"]
    return x["c"] / base - 1 <= C2_DROP and x["c"] > x["o"] and rg > 0 and (x["c"] - x["l"]) / rg >= C2_TOP


class Book:
    """연습 계좌 (현금·보유·기록)."""

    def __init__(self, path=None):
        self.path = path or (data_dir() / "state.json")
        try:
            self.s = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            self.s = {"cash": START_KRW, "pos": {}, "peak": START_KRW, "day": {}, "started": dt.date.today().isoformat()}
        self.s.setdefault("radar", {})
        self.s.setdefault("paused", False)

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def equity(self, px):
        return self.s["cash"] + sum(p["qty"] * px.get(p["coin"], p["entry"]) for p in self.s["pos"].values())

    def buy(self, key, sleeve, coin, krw, price, why, extra=None):
        krw = min(krw, self.s["cash"])
        if krw < 5000:
            return None
        fill = price * (1 + SLIP)
        qty = krw * (1 - FEE) / fill
        self.s["cash"] -= krw
        p = dict(sleeve=sleeve, coin=coin, qty=qty, entry=fill, cost=krw, t=int(time.time()), why=why, **(extra or {}))
        self.s["pos"][key] = p
        return p

    def sell(self, key, price, why):
        p = self.s["pos"].pop(key)
        fill = price * (1 - SLIP)
        got = p["qty"] * fill * (1 - FEE)
        self.s["cash"] += got
        rec = dict(sleeve=p["sleeve"], coin=p["coin"], t0=p["t"], t1=int(time.time()), entry=p["entry"], exit=fill,
                   krw=round(got - p["cost"]), ret=round((got / p["cost"] - 1) * 100, 3), why_in=p["why"], why_out=why,
                   ai=(p.get("ai") or {}).get("vote"), ai_why=(p.get("ai") or {}).get("why"))
        with open(data_dir() / "trades.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec


class Trader:
    def __init__(self, notify=None, get=None, book=None):
        self.notify = notify or (lambda t: None)
        self.get = get or market.upbit
        live = get is None
        self.funding = market.funding_24h if live else (lambda c: None)
        self.vet = ai.vet if live else None
        self.b = book or Book()
        self.px = {}
        self.uni = []
        self.fail = 0
        self.dc = {}
        self.last_ok = None

    @property
    def radar(self):
        return self.b.s["radar"]

    def prices(self, coins):
        coins = sorted(set(coins))
        out = {}
        for i in range(0, len(coins), 100):
            for t in self.get("/ticker", markets=",".join(f"KRW-{c}" for c in coins[i:i + 100])) or []:
                out[t["market"][4:]] = t["trade_price"]
        self.px.update(out)
        return out

    def day_state(self):
        today = dt.datetime.now(KST).date().isoformat()
        d = self.b.s.setdefault("day", {})
        if d.get("date") != today:
            d.update(date=today, eq0=self.b.equity(self.px), stopped=False)
        return d

    # ② 위험 검사
    def gate(self, sleeve):
        if self.b.s.get("paused"):
            return 0
        eq = self.b.equity(self.px)
        d = self.day_state()
        self.b.s["peak"] = max(self.b.s.get("peak", eq), eq)
        if sleeve != "A" and eq < d["eq0"] * (1 - DAY_LOSS_STOP):
            if not d.get("stopped"):
                d["stopped"] = True
                self.notify(f"🛑 오늘 손실 {(eq / d['eq0'] - 1) * 100:.1f}% → 오늘은 새로 안 사요")
            return 0
        size = eq * W[sleeve] / SLOTS.get(sleeve, len(A_COINS))
        if eq < self.b.s["peak"] * (1 - DD_HALF):
            size /= 2
        n_open = sum(1 for p in self.b.s["pos"].values() if p["sleeve"] == sleeve)
        if sleeve in SLOTS and n_open >= SLOTS[sleeve]:
            return 0
        return size

    # ③ 사기
    def _buy(self, sleeve, coin, why, extra=None):
        key = f"{sleeve}:{coin}"
        if key in self.b.s["pos"]:
            return None                                   # 물타기 금지
        size = self.gate(sleeve)
        px = self.px.get(coin)
        if not size or not px:
            return None
        p = self.b.buy(key, sleeve, coin, size, px, why, extra)
        if not p:
            return None
        if sleeve != "A" and self.vet:
            def bg(p=p):
                try:
                    p["ai"] = self.vet(coin, NAME[sleeve], why, f"현재가 {px:,.4g}원")
                    if p["ai"].get("vote") == "no":
                        self.notify(f"🤖 [참고만] AI는 {coin} 매수 반대: {p['ai'].get('why')}")
                    self.b.save()
                except Exception:
                    pass
            threading.Thread(target=bg, daemon=True).start()
        self.notify(f"🟢 {NAME[sleeve]} {coin} 매수 {p['cost']:,.0f}원 @ {p['entry']:,.4g}원 · {why}")
        return p

    # ④ 팔기
    def _sell(self, key, why):
        p = self.b.s["pos"][key]
        r = self.b.sell(key, self.px.get(p["coin"], p["entry"]), why)
        self.notify(f"{'🔵' if r['krw'] >= 0 else '🔴'} {NAME[r['sleeve']]} {r['coin']} 매도 {r['ret']:+.2f}% ({r['krw']:+,}원) · {why}")
        return r

    # ① 찾기 — 하루 한 번 (한국 오전 9시 1분, 일봉 마감 뒤)
    def daily(self):
        cand = market.candidates(self.get, UNIVERSE_N * 2)
        coins = sorted(set(cand) | set(A_COINS) | {p["coin"] for p in self.b.s["pos"].values()})
        self.dc = {}
        for c in coins:
            try:
                self.dc[c] = market.day_candles(self.get, c, 200)
            except Exception:
                pass
            time.sleep(0.12)
        ok = [c for c in cand if len(self.dc.get(c) or []) >= MIN_AGE]
        ok.sort(key=lambda c: -sum(x["v"] for x in self.dc[c][-20:]))
        self.uni = ok[:UNIVERSE_N]
        self.prices(coins)
        btc = self.dc.get("BTC") or []
        btc_up = bool(above_ma(btc))
        for key, p in self.b.s["pos"].items():
            if p["sleeve"] == "B" and self.dc.get(p["coin"]):
                p["ref_low"] = self.dc[p["coin"]][-1]["l"]; p["ref_d"] = self.dc[p["coin"]][-1]["d"]
        trend = {}
        for c in A_COINS:
            dc = self.dc.get(c) or []
            up = above_ma(dc)
            if up is None:
                continue
            trend[c] = dict(close=dc[-1]["c"], ma50=round(ma(dc)), up=up, gap=round((dc[-1]["c"] / ma(dc) - 1) * 100, 1))
            key = f"A:{c}"
            if up and key not in self.b.s["pos"]:
                self._buy("A", c, f"50일 평균 위 (종가 {dc[-1]['c']:,.0f})")
            elif not up and key in self.b.s["pos"]:
                self._sell(key, "50일 평균 아래로 마감 → 현금")
        hits, near = [], []
        for c in self.uni:
            dc = self.dc.get(c) or []
            if len(dc) < B_BREAK + 1:
                continue
            hi20 = max(x["h"] for x in dc[-B_BREAK - 1:-1])
            vr = dc[-1]["v"] / (sum(x["v"] for x in dc[-20:]) / 20)
            if cis_signal(dc):
                hits.append((vr, c))
            else:
                near.append(dict(coin=c, gap=round((dc[-1]["c"] / hi20 - 1) * 100, 1), vol=round(vr, 1)))
        hits.sort(reverse=True)
        bought = []
        if btc_up:
            for vr, c in hits:
                dc = self.dc[c]
                if self._buy("B", c, f"20일 신고가 돌파 + 거래량 {vr:.1f}배", {"ref_low": dc[-1]["l"], "ref_d": dc[-1]["d"]}):
                    bought.append(c)
        near.sort(key=lambda x: -x["gap"])
        self.radar.update(day=dt.datetime.now(KST).isoformat(timespec="minutes"), btc_up=btc_up, trend=trend,
                          hits=[dict(coin=c, vol=round(v, 1)) for v, c in hits], bought=bought, near=near[:8], uni=self.uni)
        self.b.save()
        return dict(btc_up=btc_up, hits=[c for _, c in hits], uni=len(self.uni))

    # 매시 정각 30초 뒤 (1시간봉 마감 뒤)
    def hourly(self):
        if not self.uni:
            self.uni = market.candidates(self.get, UNIVERSE_N)
        hits, blocked = [], []
        for c in self.uni:
            try:
                if c2_signal(market.hour_candles(self.get, c)):
                    hits.append(c)
            except Exception:
                pass
            time.sleep(0.12)
        if hits:
            self.prices(hits)
        for c in hits:
            f = self.funding(c)
            if f is not None and f >= C2_FUND_MAX:
                blocked.append(dict(coin=c, fund=round(f * 100, 3)))
                self.notify(f"⛔ 급락 반등 {c} 안 삼: 선물 펀딩비 {f * 100:.3f}% (롱이 아직 몰려 있음)")
                continue
            self._buy("C", c, "24시간 −15% 급락 뒤 강한 양봉" + (f" · 펀딩비 {f * 100:.3f}%" if f is not None else ""))
        self.radar.update(hour=dt.datetime.now(KST).isoformat(timespec="minutes"), crash=hits, crash_blocked=blocked)
        self.b.save()
        return hits

    # 매분: 팔기 검사
    def watch(self):
        pos = self.b.s["pos"]
        self.prices([p["coin"] for p in pos.values()] + ["BTC", "ETH"])
        now = int(time.time())
        for key in list(pos):
            p = pos[key]; px = self.px.get(p["coin"])
            if not px:
                continue
            if p["sleeve"] == "B":
                today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
                entered = dt.datetime.fromtimestamp(p["t"], dt.timezone.utc).strftime("%Y-%m-%d")
                if today > entered and p.get("ref_d", "") >= entered and p.get("ref_low") and px < p["ref_low"]:
                    self._sell(key, f"전일 저가 {p['ref_low']:,.4g} 이탈")
            elif p["sleeve"] == "C":
                if px <= p["entry"] * (1 - C2_STOP):
                    self._sell(key, "손절 −5%")
                elif now - p["t"] >= C2_HOLD:
                    self._sell(key, "24시간 보유 끝")
        self.last_ok = now
        self.b.save()

    def snapshot(self):
        """평가금 기록 (1시간마다) → 앱 그래프."""
        eq = self.b.equity(self.px)
        with open(data_dir() / "equity.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(t=int(time.time()), eq=round(eq))) + "\n")

    def status(self) -> str:
        eq = self.b.equity(self.px)
        L = [f"연습 계좌 평가금 {eq:,.0f}원 ({(eq / START_KRW - 1) * 100:+.2f}%) · 현금 {self.b.s['cash']:,.0f}원"
             + (" · ⏸ 새 매수 멈춤" if self.b.s.get("paused") else "")]
        for key, p in sorted(self.b.s["pos"].items()):
            px = self.px.get(p["coin"], p["entry"])
            L.append(f"  {NAME[p['sleeve']]} {p['coin']}: {(px / p['entry'] - 1) * 100:+.2f}%")
        if not self.b.s["pos"]:
            L.append("  보유 없음 (조건 맞는 코인 기다리는 중)")
        return "\n".join(L)

    def set_paused(self, v: bool):
        self.b.s["paused"] = bool(v); self.b.save()
        self.notify("⏸ 새 매수를 멈췄어요 (보유 코인 팔기 규칙은 계속)" if v else "▶️ 새 매수를 다시 시작해요")

    def loop(self):
        last_day = self.b.s.get("last_daily")
        last_hour = None
        last_snap = 0
        while True:
            try:
                now = dt.datetime.now(KST)
                if (now.hour, now.minute) >= (9, 1) and last_day != now.date().isoformat():
                    info = self.daily()
                    last_day = now.date().isoformat(); self.b.s["last_daily"] = last_day; self.b.save()
                    self.notify(self.status() + "\n" + report(7, short=True) +
                                f"\n오늘 판단: BTC {'50일선 위 → 돌파 매수 허용' if info['btc_up'] else '50일선 아래 → 돌파 매수 쉼'} · 돌파 {len(info['hits'])}개")
                hk = now.strftime("%Y-%m-%dT%H")
                if now.second >= 30 and last_hour != hk:
                    last_hour = hk
                    self.hourly()
                self.watch()
                if time.time() - last_snap >= 3600:
                    self.snapshot(); last_snap = time.time()
                self.fail = 0
            except Exception as e:
                self.fail += 1
                if self.fail in (10, 300):
                    self.notify(f"업비트 시세를 못 받고 있어요 ({type(e).__name__})")
            time.sleep(60 if self.fail == 0 else 30)


def load(days=30) -> list:
    f = data_dir() / "trades.jsonl"
    if not f.exists():
        return []
    cut = time.time() - days * 86400
    return [r for r in (json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()) if r["t1"] >= cut]


def equity_hist(days=90) -> list:
    f = data_dir() / "equity.jsonl"
    if not f.exists():
        return []
    cut = time.time() - days * 86400
    return [r for r in (json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()) if r["t"] >= cut]


def stats(rs):
    if not rs:
        return None
    return dict(n=len(rs), win=round(sum(r["krw"] > 0 for r in rs) / len(rs) * 100), pnl=sum(r["krw"] for r in rs),
                avg=round(sum(r["ret"] for r in rs) / len(rs), 2))


def report(days=7, short=False) -> str:
    T = load(days)
    if not T:
        return f"최근 {days}일 끝난 거래 없음"
    L = [] if short else [f"코인봇 성적 (최근 {days}일 · 연습)"]
    for s in ("A", "B", "C", None):
        st = stats([r for r in T if s is None or r["sleeve"] == s])
        if st:
            L.append(f"{'합계' if s is None else NAME[s]}: {st['n']}건 승률 {st['win']}% 손익 {st['pnl']:+,}원")
    if not short:
        for v, nm in (("yes", "AI 찬성"), ("no", "AI 반대")):
            st = stats([r for r in T if r.get("ai") == v])
            if st:
                L.append(f"{nm}였던 거래: {st['n']}건 평균 {st['avg']:+.2f}% (AI 의견은 기록만)")
        L.append("CIS 돌파는 승률 35~40%가 정상 (작게 자주 잃고 크게 범).")
    return "\n".join(L)


def summary(t: "Trader") -> dict:
    """앱 화면용 한 번에 (인터넷 호출 없음)."""
    b = t.b; px = t.px
    eq = b.equity(px)
    pos = []
    for key, p in b.s["pos"].items():
        cur = px.get(p["coin"], p["entry"])
        pos.append(dict(key=key, sleeve=p["sleeve"], coin=p["coin"], cost=round(p["cost"]), now=round(p["qty"] * cur),
                        pct=round((cur / p["entry"] - 1) * 100, 2), entry=p["entry"], px=cur, t=p["t"], why=p.get("why"),
                        stop=(p.get("ref_low") if p["sleeve"] == "B" else p["entry"] * (1 - C2_STOP) if p["sleeve"] == "C" else None),
                        ai=p.get("ai")))
    T = load(3650)
    sleeves = {}
    for s in "ABC":
        mine = [x for x in pos if x["sleeve"] == s]
        sleeves[s] = dict(name=NAME[s], weight=W[s], slots=SLOTS.get(s, len(A_COINS)), used=len(mine),
                          invested=sum(x["now"] for x in mine), stats=stats([r for r in T if r["sleeve"] == s]))
    return dict(eq=round(eq), start=START_KRW, ret=round((eq / START_KRW - 1) * 100, 2), cash=round(b.s["cash"]),
                peak=round(b.s.get("peak", eq)), started=b.s.get("started"), paused=b.s.get("paused", False),
                day=b.s.get("day", {}), pos=sorted(pos, key=lambda x: x["sleeve"]), sleeves=sleeves, radar=b.s.get("radar", {}),
                btc=px.get("BTC"), eth=px.get("ETH"), last_ok=t.last_ok,
                all=stats(T), ai=dict(yes=stats([r for r in T if r.get("ai") == "yes"]), no=stats([r for r in T if r.get("ai") == "no"])),
                ai_err=ai.LAST_ERR)

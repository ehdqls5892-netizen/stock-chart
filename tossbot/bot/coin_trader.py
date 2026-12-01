"""코인 자동매매 (연습 계좌 · 실제 주문 없음). 업비트 원화 시장 공개 시세(키 필요 없음)로 '샀다고 치고' 굴림.

8년 자료(2019~2026, 40개 코인)로 '고치는 기간 2019~22 / 확인 기간 2023~' 둘 다 통과한 방식만 씀.
역할을 나눔:  ① 찾기(스캐너) → ② 위험 검사(리스크) → ③ 사기(진입) → ④ 팔기(청산)

바구니 (계좌 비중)
  A 큰 코인 추세 40% : BTC·ETH 각 20%. 전날 종가가 50일 평균 위면 보유, 아래면 현금. (하락장 피하기 = 숏 대신)
  B CIS 돌파      40% : 20일 신고가 + 거래량 1.5배 + BTC 50일선 위 → 다음날 시작에 삼. 전일 저가 깨면 즉시 팖. 8칸(칸당 5%).
                         물타기 없음. (사용자가 보내준 'CIS 매매법' 그대로)
  C 급락 반등      20% : 1시간봉 24시간 −15% 급락 뒤 강한 양봉 → 다음 시간에 삼. 손절 −5% · 최대 24시간. 5칸(칸당 4%).
                         단, 바이낸스 선물 펀딩비가 0.03%↑(롱 쏠림)이면 안 삼.
위험 관리
  - 하루 손실 −6% 넘으면 그날 새로 안 삼 · 고점 대비 −25% 넘으면 새 진입 크기 절반
  - 업비트 '유의' 코인, 하루 거래대금 10억원 미만, 스테이블코인(USDT·USDC) 제외
  - 한 코인에 같은 바구니로 두 번 안 삼(물타기 금지)
비용: 수수료 0.05% + 미끄러짐 0.05% (한쪽) 반영.
시간: 업비트 일봉은 오전 9시(한국)에 바뀜 → 9시 1분에 하루 판단.
"""
import datetime as dt
import json
import os
import threading
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
API = "https://api.upbit.com/v1"
START_KRW = 10_000_000
FEE = 0.0005
SLIP = 0.0005
W = {"A": 0.40, "B": 0.40, "C": 0.20}
SLOTS = {"B": 8, "C": 5}
A_COINS = ["BTC", "ETH"]
UNIVERSE_N = 40
MIN_AGE = 120                 # 상장 4달 미만 새 코인 제외 (시험한 코인들은 오래된 큰 코인 → 같은 조건으로)
MIN_VALUE = 1_000_000_000
STABLE = {"USDT", "USDC", "USDS", "DAI", "TUSD", "USDE"}
DAY_LOSS_STOP = 0.06
DD_HALF = 0.25
C2_DROP, C2_TOP, C2_STOP, C2_HOLD = -0.15, 0.7, 0.05, 24 * 3600
B_BREAK, B_VOL = 20, 1.5
A_MA = 50
NAME = {"A": "큰코인 추세", "B": "CIS 돌파", "C": "급락 반등"}
KST = dt.timezone(dt.timedelta(hours=9))


def log_dir() -> Path:
    d = ROOT / "logs" / "coinbot"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get(path, **params):
    for k in range(3):
        try:
            r = requests.get(API + path, params=params, timeout=10)
            if r.status_code == 429:
                time.sleep(1 + k); continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if k == 2:
                raise
            time.sleep(1)


# ── ① 찾기 ────────────────────────────────────────────
def day_candles(get, coin, n=60):
    """완성된 일봉만 (오늘 진행 중인 봉 뺌), 오래된 것 → 최근 순."""
    rows = get("/candles/days", market=f"KRW-{coin}", count=n + 1) or []
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    out = [dict(d=r["candle_date_time_utc"][:10], o=r["opening_price"], h=r["high_price"], l=r["low_price"],
                c=r["trade_price"], v=r["candle_acc_trade_price"]) for r in rows]
    out = [x for x in out if x["d"] < today]
    return sorted(out, key=lambda x: x["d"])[-n:]


def hour_candles(get, coin, n=26):
    rows = get("/candles/minutes/60", market=f"KRW-{coin}", count=n + 1) or []
    now_h = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H")
    out = [dict(t=r["candle_date_time_utc"], o=r["opening_price"], h=r["high_price"], l=r["low_price"], c=r["trade_price"]) for r in rows]
    out = [x for x in out if x["t"][:13] < now_h]
    return sorted(out, key=lambda x: x["t"])[-n:]


def universe(get):
    mk = get("/market/all", isDetails="true") or []
    ok = {}
    for m in mk:
        code = m.get("market", "")
        if not code.startswith("KRW-"):
            continue
        coin = code[4:]
        ev = m.get("market_event") or {}
        warn = ev.get("warning") or m.get("market_warning") == "CAUTION"
        if coin in STABLE or warn:
            continue
        ok[code] = coin
    tk = []
    codes = list(ok)
    for i in range(0, len(codes), 100):
        tk += get("/ticker", markets=",".join(codes[i:i + 100])) or []
    tk = [t for t in tk if (t.get("acc_trade_price_24h") or 0) >= MIN_VALUE]
    tk.sort(key=lambda t: -(t.get("acc_trade_price_24h") or 0))
    return [ok[t["market"]] for t in tk[:UNIVERSE_N * 2]]       # 후보 80개 → daily()에서 20일 평균 거래대금 상위 40개로 줄임


def cis_signal(dc):
    """dc: 완성된 일봉 (최근이 끝). 마지막 날이 20일 신고가 + 거래량 1.5배?"""
    if len(dc) < B_BREAK + 1:
        return False
    last = dc[-1]; prev = dc[-B_BREAK - 1:-1]
    vma = sum(x["v"] for x in dc[-20:]) / 20          # 백테스트와 같게: 마지막 날 포함 20일 평균
    return last["c"] > max(x["h"] for x in prev) and last["v"] > B_VOL * vma


def above_ma(dc, n=A_MA):
    if len(dc) < n:
        return None
    return dc[-1]["c"] > sum(x["c"] for x in dc[-n:]) / n


C2_FUND_MAX = 0.0003         # 급락인데 롱이 아직 몰려 있으면(펀딩비 0.03%↑) 더 털릴 수 있어 안 삼 — 2019~22 206건 거래당 −1.0%


def funding_24h(coin):
    """바이낸스 선물 직전 24시간(3번) 평균 펀딩비. 못 받으면 None (그땐 거르지 않음)."""
    sym = {"SHIB": "1000SHIB", "PEPE": "1000PEPE", "BONK": "1000BONK"}.get(coin, coin) + "USDT"
    try:
        r = requests.get("https://fapi.binance.com/fapi/v1/fundingRate", params={"symbol": sym, "limit": 3}, timeout=8)
        if r.status_code != 200:
            return None
        xs = [float(x["fundingRate"]) for x in r.json()]
        return sum(xs) / len(xs) if xs else None
    except Exception:
        return None


def coin_news(coin, n=8):
    """구글 뉴스 최근 24시간 제목 (영어·한국어)."""
    import re as _re
    from urllib.parse import quote
    out = []
    for q, hl in ((f"{coin} crypto", "hl=en-US&gl=US&ceid=US:en"), (f"{coin} 코인", "hl=ko&gl=KR&ceid=KR:ko")):
        try:
            r = requests.get(f"https://news.google.com/rss/search?q={quote(q + ' when:1d')}&{hl}", timeout=8)
            out += [_re.sub(r"<.*?>", "", x) for x in _re.findall(r"<item>.*?<title>(.*?)</title>", r.text, _re.S)[:n]]
        except Exception:
            pass
    return out[: 2 * n]


def ai_vet(coin, sleeve, why, facts, call=None):
    """영상의 'VET'처럼 AI에게 사도 되는지 묻기. 지금은 기록만 (막지 않음) → 30건 넘으면 AI 찬성/반대 성적 비교해서 쓸지 결정."""
    from . import news_judge as NJ
    heads = coin_news(coin)
    prompt = (f"너는 15년차 코인 트레이더. 자동매매가 업비트 {coin} 을(를) 사려고 함. 방식: {NAME[sleeve]} ({why}).\n"
              f"차트 사실: {facts}\n최근 24시간 뉴스 제목:\n" + "\n".join(f"- {h}" for h in heads) +
              "\n상장폐지·해킹·거래정지·대규모 물량 해제 같은 큰 악재가 있으면 no. 그 외엔 차트 규칙을 존중해 yes 쪽으로. "
              'JSON 만: {"vote":"yes"|"no","conf":0~1,"why":"한 줄"}')
    model = os.getenv("CLAUDE_MODEL", "").strip() or "claude-opus-5-5"
    d = (call or NJ._call)(prompt, model) or {}
    return dict(vote=d.get("vote"), conf=d.get("conf"), why=str(d.get("why", ""))[:120], n_news=len(heads), err=NJ.LAST_ERR if not d else None)


def c2_signal(hc):
    if len(hc) < 25:
        return False
    x = hc[-1]; base = hc[-25]["c"]
    rg = x["h"] - x["l"]
    return x["c"] / base - 1 <= C2_DROP and x["c"] > x["o"] and rg > 0 and (x["c"] - x["l"]) / rg >= C2_TOP


# ── 계좌 ─────────────────────────────────────────────
class Book:
    def __init__(self, path=None):
        self.path = path or (log_dir() / "state.json")
        try:
            self.s = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            self.s = {"cash": START_KRW, "pos": {}, "peak": START_KRW, "day": {}, "started": dt.date.today().isoformat()}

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
                   ai=(p.get("ai") or {}).get("vote"))
        with open(log_dir() / "trades.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec


# ── ②③④ 위험 검사 · 사기 · 팔기 ─────────────────────────
class Trader:
    def __init__(self, notify=None, get=None, book=None):
        self.notify = notify or (lambda t: None)
        self.get = get or _get
        self.funding = funding_24h if get is None else (lambda c: None)
        self.vet = ai_vet if get is None else None
        self.b = book or Book()
        self.px = {}
        self.uni = []
        self.fail = 0
        self.dc = {}

    # 시세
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

    def gate(self, sleeve):
        """② 위험 검사 → 칸 크기(원) 또는 0"""
        eq = self.b.equity(self.px)
        d = self.day_state()
        self.b.s["peak"] = max(self.b.s.get("peak", eq), eq)
        if sleeve != "A" and eq < d["eq0"] * (1 - DAY_LOSS_STOP):
            if not d.get("stopped"):
                d["stopped"] = True
                self.notify(f"🛑 코인: 오늘 손실 {(eq / d['eq0'] - 1) * 100:.1f}% → 오늘은 새로 안 사요")
            return 0
        size = eq * W[sleeve] / SLOTS.get(sleeve, len(A_COINS))
        if eq < self.b.s["peak"] * (1 - DD_HALF):
            size /= 2
        n_open = sum(1 for p in self.b.s["pos"].values() if p["sleeve"] == sleeve)
        if sleeve in SLOTS and n_open >= SLOTS[sleeve]:
            return 0
        return size

    def _buy(self, sleeve, coin, why, extra=None):
        key = f"{sleeve}:{coin}"
        if key in self.b.s["pos"]:
            return None                                   # 물타기 금지
        size = self.gate(sleeve)
        px = self.px.get(coin)
        if not size or not px:
            return None
        p = self.b.buy(key, sleeve, coin, size, px, why, extra)
        if p and sleeve != "A" and self.vet:
            def bg(p=p, coin=coin):
                try:
                    p["ai"] = self.vet(coin, sleeve, why, f"현재가 {px:,.4g}원")
                    if p["ai"].get("vote") == "no":
                        self.notify(f"🤖 [연습·참고만] AI는 {coin} 매수 반대: {p['ai'].get('why')}")
                except Exception:
                    pass
            threading.Thread(target=bg, daemon=True).start()
        if p:
            self.notify(f"🟢 [연습] {NAME[sleeve]} {coin} 매수 {p['cost']:,.0f}원 @ {p['entry']:,.4g}원 · {why}")
        return p

    def _sell(self, key, why):
        p = self.b.s["pos"][key]
        px = self.px.get(p["coin"], p["entry"])
        r = self.b.sell(key, px, why)
        self.notify(f"{'🔵' if r['krw'] >= 0 else '🔴'} [연습] {NAME[r['sleeve']]} {r['coin']} 매도 {r['ret']:+.2f}% ({r['krw']:+,}원) · {why}")
        return r

    # 하루 한 번 (오전 9시 1분, 일봉 마감 뒤)
    def daily(self):
        cand = universe(self.get)
        coins = sorted(set(cand) | set(A_COINS) | {p["coin"] for p in self.b.s["pos"].values()})
        self.dc = {}
        for c in coins:
            try:
                self.dc[c] = day_candles(self.get, c, 200)
            except Exception:
                pass
            time.sleep(0.12)
        # 하루 반짝 몰린 코인 말고 꾸준히 거래 많은 코인: 상장 4달↑ + 20일 평균 거래대금 상위 40
        ok = [c for c in cand if len(self.dc.get(c) or []) >= MIN_AGE]
        ok.sort(key=lambda c: -sum(x["v"] for x in self.dc[c][-20:]))
        self.uni = ok[:UNIVERSE_N]
        self.prices(coins)
        btc = self.dc.get("BTC") or []
        btc_up = bool(above_ma(btc))
        # ④ B 기준가(전일 저가) 새로
        for key, p in self.b.s["pos"].items():
            if p["sleeve"] == "B" and self.dc.get(p["coin"]):
                p["ref_low"] = self.dc[p["coin"]][-1]["l"]; p["ref_d"] = self.dc[p["coin"]][-1]["d"]
        # A 큰 코인 추세
        for c in A_COINS:
            up = above_ma(self.dc.get(c) or [])
            key = f"A:{c}"
            if up is None:
                continue
            if up and key not in self.b.s["pos"]:
                self._buy("A", c, f"50일 평균 위 (종가 {self.dc[c][-1]['c']:,.0f})")
            elif not up and key in self.b.s["pos"]:
                self._sell(key, "50일 평균 아래로 마감 → 현금")
        # B CIS 돌파 (BTC 50일선 위일 때만)
        hits = []
        if btc_up:
            for c in self.uni:
                dc = self.dc.get(c) or []
                if cis_signal(dc):
                    hits.append((dc[-1]["v"] / (sum(x["v"] for x in dc[-20:]) / 20), c))
        hits.sort(reverse=True)                           # 거래량 많이 터진 순
        for _, c in hits:
            dc = self.dc[c]
            self._buy("B", c, f"20일 신고가 돌파 + 거래량 {_:.1f}배", {"ref_low": dc[-1]["l"], "ref_d": dc[-1]["d"]})
        self.b.save()
        return dict(btc_up=btc_up, hits=[c for _, c in hits], uni=len(self.uni))

    # 매시 정각 30초 뒤 (1시간봉 마감 뒤)
    def hourly(self):
        if not self.uni:
            self.uni = universe(self.get)[:UNIVERSE_N]
        hits = []
        for c in self.uni:
            try:
                if c2_signal(hour_candles(self.get, c)):
                    hits.append(c)
            except Exception:
                pass
            time.sleep(0.12)
        if hits:
            self.prices(hits)
        for c in hits:
            f = self.funding(c)
            if f is not None and f >= C2_FUND_MAX:
                self.notify(f"⛔ [연습] 급락 반등 {c} 안 삼: 선물 펀딩비 {f * 100:.3f}% (롱이 아직 몰려 있음 → 더 털릴 위험)")
                continue
            self._buy("C", c, "24시간 −15% 급락 뒤 강한 양봉" + (f" · 펀딩비 {f * 100:.3f}%" if f is not None else ""), {"stop": None})
        self.b.save()
        return hits

    # 매분: ④ 팔기 검사
    def watch(self):
        pos = self.b.s["pos"]
        if not pos:
            return
        self.prices([p["coin"] for p in pos.values()])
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
        self.b.save()

    def status(self) -> str:
        try:
            self.prices([p["coin"] for p in self.b.s["pos"].values()] + ["BTC"])
        except Exception:
            pass
        eq = self.b.equity(self.px)
        L = [f"🪙 코인 자동매매 [연습 계좌 · 실제 주문 없음]",
             f"평가금 {eq:,.0f}원 ({(eq / START_KRW - 1) * 100:+.2f}%, 시작 {self.b.s.get('started')}) · 현금 {self.b.s['cash']:,.0f}원"]
        for key, p in sorted(self.b.s["pos"].items()):
            px = self.px.get(p["coin"], p["entry"])
            L.append(f"  {NAME[p['sleeve']]} {p['coin']}: {(px / p['entry'] - 1) * 100:+.2f}% ({p['cost']:,.0f}원)")
        if not self.b.s["pos"]:
            L.append("  보유 없음 (조건 맞는 코인 기다리는 중)")
        return "\n".join(L)

    def loop(self):
        last_day = self.b.s.get("last_daily")
        last_hour = None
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
                self.fail = 0
            except Exception as e:
                self.fail += 1
                if self.fail in (10, 300):
                    self.notify(f"🪙 코인 자동매매(연습): 업비트 시세를 못 받고 있어요 ({type(e).__name__})")
            time.sleep(60 if self.fail == 0 else 30)


def load(days=30) -> list:
    f = log_dir() / "trades.jsonl"
    if not f.exists():
        return []
    cut = time.time() - days * 86400
    return [r for r in (json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()) if r["t1"] >= cut]


def report(days=7, short=False) -> str:
    T = load(days)
    if not T:
        return f"최근 {days}일 끝난 거래 없음"
    L = [] if short else [f"🪙 코인 자동매매 성적 (최근 {days}일 · 연습)"]
    for s in ("A", "B", "C", None):
        rs = [r for r in T if s is None or r["sleeve"] == s]
        if not rs:
            continue
        w = sum(r["krw"] > 0 for r in rs)
        L.append(f"{'합계' if s is None else NAME[s]}: {len(rs)}건 승률 {w / len(rs) * 100:.0f}% 손익 {sum(r['krw'] for r in rs):+,}원")
    if not short:
        for v, nm in (("yes", "AI 찬성"), ("no", "AI 반대")):
            rs = [r for r in T if r.get("ai") == v]
            if rs:
                L.append(f"{nm}였던 거래: {len(rs)}건 평균 {sum(r['ret'] for r in rs) / len(rs):+.2f}% (AI 의견은 아직 기록만, 막지 않음)")
        L.append("기준: 8년 시험에서 CIS 돌파 승률은 35~40% 정도(작게 자주 잃고 크게 범). 승률 낮다고 고장 아님.")
    return "\n".join(L)


def summary() -> dict:
    """휴대폰 앱용 (인터넷 호출 없음: 마지막으로 받은 시세로 계산)."""
    t = _T
    b = t.b if t else Book()
    px = t.px if t else {}
    eq = b.equity(px)
    pos = [dict(sleeve=NAME[p["sleeve"]], coin=p["coin"], pct=round((px.get(p["coin"], p["entry"]) / p["entry"] - 1) * 100, 2),
                cost=round(p["cost"])) for p in b.s["pos"].values()]
    T = load(30)
    return dict(eq=round(eq), ret=round((eq / START_KRW - 1) * 100, 2), cash=round(b.s["cash"]), started=b.s.get("started"),
                pos=pos, n30=len(T), pnl30=sum(r["krw"] for r in T), win30=round(sum(r["krw"] > 0 for r in T) / len(T) * 100) if T else None,
                recent=[dict(coin=r["coin"], sleeve=NAME[r["sleeve"]], ret=r["ret"], why=r["why_out"]) for r in T[-5:]][::-1])


_T = None


def trader():
    global _T
    if _T is None:
        _T = Trader()
    return _T


def start(notify=None):
    global _T
    if os.getenv("TOSSBOT_OFFLINE") == "1" or (_T and getattr(_T, "_running", False)):
        return
    _T = Trader(notify)
    _T._running = True
    threading.Thread(target=_T.loop, daemon=True).start()

"""시장 자료: 업비트 공개 시세(키 필요 없음) · 바이낸스 선물 펀딩비 · 구글 뉴스 제목."""
import datetime as dt
import re
import time
from urllib.parse import quote

import requests

API = "https://api.upbit.com/v1"
STABLE = {"USDT", "USDC", "USDS", "DAI", "TUSD", "USDE"}
MIN_VALUE = 1_000_000_000          # 하루 거래대금 10억원 미만 제외


def upbit(path, **params):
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


def day_candles(get, coin, n=60):
    """완성된 일봉만 (오늘 진행 중인 봉 뺌), 오래된 것 → 최근 순. 업비트 일봉은 한국 오전 9시(UTC 0시)에 바뀜."""
    rows = get("/candles/days", market=f"KRW-{coin}", count=min(n + 1, 200)) or []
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


def candidates(get, n=80):
    """업비트 원화 시장 중 '유의'·스테이블코인·거래 적은 코인 빼고 24시간 거래대금 상위 n개."""
    mk = get("/market/all", isDetails="true") or []
    ok = {}
    for m in mk:
        code = m.get("market", "")
        if not code.startswith("KRW-"):
            continue
        coin = code[4:]
        ev = m.get("market_event") or {}
        if coin in STABLE or ev.get("warning") or m.get("market_warning") == "CAUTION":
            continue
        ok[code] = coin
    tk = []
    codes = list(ok)
    for i in range(0, len(codes), 100):
        tk += get("/ticker", markets=",".join(codes[i:i + 100])) or []
    tk = [t for t in tk if (t.get("acc_trade_price_24h") or 0) >= MIN_VALUE]
    tk.sort(key=lambda t: -(t.get("acc_trade_price_24h") or 0))
    return [ok[t["market"]] for t in tk[:n]]


def funding_24h(coin):
    """바이낸스 선물 직전 24시간(3번) 평균 펀딩비 (+면 롱이 많음). 못 받으면 None."""
    sym = {"SHIB": "1000SHIB", "PEPE": "1000PEPE", "BONK": "1000BONK"}.get(coin, coin) + "USDT"
    try:
        r = requests.get("https://fapi.binance.com/fapi/v1/fundingRate", params={"symbol": sym, "limit": 3}, timeout=8)
        if r.status_code != 200:
            return None
        xs = [float(x["fundingRate"]) for x in r.json()]
        return sum(xs) / len(xs) if xs else None
    except Exception:
        return None


def news(coin, n=8):
    """구글 뉴스 최근 24시간 제목 (영어·한국어)."""
    out = []
    for q, hl in ((f"{coin} crypto", "hl=en-US&gl=US&ceid=US:en"), (f"{coin} 코인", "hl=ko&gl=KR&ceid=KR:ko")):
        try:
            r = requests.get(f"https://news.google.com/rss/search?q={quote(q + ' when:1d')}&{hl}", timeout=8)
            out += [re.sub(r"<.*?>", "", x) for x in re.findall(r"<item>.*?<title>(.*?)</title>", r.text, re.S)[:n]]
        except Exception:
            pass
    return out[: 2 * n]

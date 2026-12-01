"""선물 시장 '쏠림' 자료 받기 (바이낸스 공개 자료, 키 필요 없음).
- 펀딩비(8시간마다): 롱이 많으면 +, 숏이 많으면 −  → 전 코인, 월별 파일
- 미결제약정·롱숏 비율(5분): 큰 코인만, 일별 파일 → 하루 마지막 값과 하루 평균만 남김
결과: OUT/coin-fut.pkl.gz = {"fund": {코인: [(초, 펀딩비)]}, "met": {코인: [(초(날), 미결제약정USDT, 상위 롱숏비, 전체 롱숏비, 테이커 매수/매도비)]}}
사용: python coin_futdata.py OUT_DIR
"""
import csv
import datetime as dt
import gzip
import io
import pickle
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coin_data import COINS, months  # noqa: E402

BIG = ["BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "AVAX", "LINK", "SUI", "TRX"]
S = requests.Session()
BASE = "https://data.binance.vision/data/futures/um"


def get(url):
    for _ in range(3):
        try:
            r = S.get(url, timeout=30)
            return r if r.status_code == 200 else None
        except Exception:
            time.sleep(2)
    return None


def rows(r):
    z = zipfile.ZipFile(io.BytesIO(r.content))
    return [row for row in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))) if row]


def fund(c):
    sym = "1000SHIBUSDT" if c == "SHIB" else "1000PEPEUSDT" if c == "PEPE" else f"{c}USDT"
    out = []
    for m in months(2019):
        r = get(f"{BASE}/monthly/fundingRate/{sym}/{sym}-fundingRate-{m}.zip")
        if not r:
            continue
        for row in rows(r):
            if row[0][:1].isdigit():
                t = int(row[0]); t = t // 1000 if t > 1e14 else t
                out.append((t // 1000, float(row[2])))
    return c, sorted(out)


def met_day(sym, d):
    r = get(f"{BASE}/daily/metrics/{sym}/{sym}-metrics-{d}.zip")
    if not r:
        return None
    R = [x for x in rows(r) if x[0][:1].isdigit()]
    if not R:
        return None
    last = R[-1]
    # create_time, symbol, sum_open_interest, sum_open_interest_value, count_toptrader_long_short_ratio,
    # sum_toptrader_long_short_ratio, count_long_short_ratio, sum_taker_long_short_vol_ratio
    def f(v):
        try:
            return float(v)
        except ValueError:
            return float("nan")
    taker = [f(x[7]) for x in R]
    taker = [v for v in taker if v == v]
    t = int(dt.datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp())
    return (t, f(last[3]), f(last[5]), f(last[6]), sum(taker) / len(taker) if taker else float("nan"))


def met(c):
    sym = f"{c}USDT"
    d = dt.date(2021, 12, 1); end = dt.date.today()
    days = []
    while d < end:
        days.append(d.isoformat()); d += dt.timedelta(days=1)
    with ThreadPoolExecutor(8) as ex:
        out = [x for x in ex.map(lambda dd: met_day(sym, dd), days) if x]
    return c, out


def main():
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    F = {}
    with ThreadPoolExecutor(6) as ex:
        for c, v in ex.map(fund, COINS):
            if v:
                F[c] = v
                print("펀딩", c, len(v), flush=True)
    M = {}
    for c in BIG:
        c, v = met(c)
        if v:
            M[c] = v
            print("미결제·롱숏", c, len(v), flush=True)
    pickle.dump({"fund": F, "met": M}, gzip.open(out / "coin-fut.pkl.gz", "wb"))


if __name__ == "__main__":
    main()

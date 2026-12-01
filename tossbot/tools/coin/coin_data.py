"""코인 1시간봉 받기 (바이낸스 공개 자료 data.binance.vision, 키 필요 없음).
업비트 원화 시장에도 있는 큰 코인들. USDT 가격이지만 수익률 시험엔 원화와 같음.
사용: python coin_data.py OUT_DIR [시작년도]
"""
import csv
import datetime as dt
import gzip
import io
import pickle
import sys
import time
import zipfile
from pathlib import Path

import requests

COINS = ["BTC", "ETH", "XRP", "SOL", "DOGE", "ADA", "AVAX", "LINK", "DOT", "TRX", "BCH", "LTC", "ETC", "XLM", "NEAR",
         "ATOM", "HBAR", "SUI", "APT", "ARB", "OP", "SHIB", "PEPE", "SAND", "MANA", "AAVE", "UNI", "FIL", "INJ", "SEI",
         "ALGO", "VET", "EOS", "THETA", "AXS", "CHZ", "GRT", "STX", "IMX", "ONDO"]


def months(y0):
    d = dt.date(y0, 1, 1)
    end = dt.date.today().replace(day=1)
    while d < end:
        yield d.strftime("%Y-%m")
        d = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)


def main():
    out = Path(sys.argv[1])
    y0 = int(sys.argv[2]) if len(sys.argv) > 2 else 2019
    out.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    data = {}
    for c in COINS:
        sym = f"{c}USDT"
        rows = []
        for m in months(y0):
            url = f"https://data.binance.vision/data/spot/monthly/klines/{sym}/1h/{sym}-1h-{m}.zip"
            for _ in range(3):
                try:
                    r = s.get(url, timeout=30)
                    break
                except Exception:
                    time.sleep(2)
            else:
                continue
            if r.status_code != 200:
                continue
            z = zipfile.ZipFile(io.BytesIO(r.content))
            for row in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))):
                if not row or not row[0][:1].isdigit():
                    continue
                t = int(row[0])
                t = t // 1000 if t > 1e14 else t          # 2025년부터 마이크로초
                rows.append((t // 1000, float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[7])))  # 초, 시고저종, 거래대금(USDT)
        rows.sort()
        if rows:
            data[c] = rows
            print(c, len(rows), dt.datetime.utcfromtimestamp(rows[0][0]).date(), "~", dt.datetime.utcfromtimestamp(rows[-1][0]).date(), flush=True)
    pickle.dump(data, gzip.open(out / "coin-1h.pkl.gz", "wb"))


if __name__ == "__main__":
    main()

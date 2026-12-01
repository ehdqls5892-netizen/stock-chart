"""코인 초단타 시험 (1분봉, 바이낸스 공개 자료). 실시간 연습 기록(coin_paper)의 S1~S4 와 같은 생각을 1분봉으로 과거에 돌려봄.
- 1분봉엔 '테이커 매수량'이 있어서 매수세(시장가로 사는 쪽 비율)를 볼 수 있음
- 비용 왕복 0.14% (업비트 수수료 0.05%×2 + 미끄러짐 0.02%×2) / 지정가로 잡았다고 치면 0.10%
- 신호 다음 분 시가에 들어감. 롱·숏 둘 다 (숏 = 선물 또는 빌려 팔기 가정)
고치는 기간 2024 / 확인 기간 2025~
사용: python coin_fast.py OUT_DIR  (자료 없으면 받음)
"""
import csv
import datetime as dt
import gzip
import io
import pickle
import sys
import time
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np

COINS = ["BTC", "ETH", "XRP", "SOL", "DOGE"]
SPLIT = dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc).timestamp()


def fetch(out):
    import requests
    s = requests.Session(); D = {}
    for c in COINS:
        sym = f"{c}USDT"; R = []
        d = dt.date(2024, 1, 1); end = dt.date.today().replace(day=1)
        while d < end:
            m = d.strftime("%Y-%m")
            for _ in range(3):
                try:
                    r = s.get(f"https://data.binance.vision/data/spot/monthly/klines/{sym}/1m/{sym}-1m-{m}.zip", timeout=60); break
                except Exception:
                    time.sleep(2)
            else:
                r = None
            if r is not None and r.status_code == 200:
                z = zipfile.ZipFile(io.BytesIO(r.content))
                for row in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))):
                    if row and row[0][:1].isdigit():
                        t = int(row[0]); t = t // 1000 if t > 1e14 else t
                        R.append((t // 1000, float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[7]), float(row[10])))
            d = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        R.sort()
        D[c] = np.array(R, dtype=np.float64)
        print(c, len(R), flush=True)
    pickle.dump(D, gzip.open(out / "coin-1m.pkl.gz", "wb"))
    return D


def roll(x, w, fn):
    from numpy.lib.stride_tricks import sliding_window_view as sw
    out = np.full(len(x), np.nan)
    out[w:] = fn(sw(x[:-1], w), axis=1)[: len(x) - w]       # 직전 w개 (지금 봉 제외)
    return out


def sim(a, sig, side, tp, sl, hold):
    t, o, h, l, c = a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4]
    idx = np.flatnonzero(sig); n = len(c); last = -1; T = []
    for i in idx:
        if i <= last or i + 1 >= n:
            continue
        e = o[i + 1]; px = None; j = i + 1
        while j < n and j <= i + hold:
            if side > 0:
                if l[j] <= e * (1 - sl): px = min(e * (1 - sl), o[j]); break
                if h[j] >= e * (1 + tp): px = max(e * (1 + tp), o[j]); break
            else:
                if h[j] >= e * (1 + sl): px = max(e * (1 + sl), o[j]); break
                if l[j] <= e * (1 - tp): px = min(e * (1 - tp), o[j]); break
            j += 1
        if px is None:
            j = min(j, n - 1); px = c[j]
        T.append((t[i + 1], (px / e - 1) * side))
        last = j
    return T


def rep(name, T, cost):
    out = []
    for lab, s in (("2024", [r for t, r in T if t < SPLIT]), ("2025~", [r for t, r in T if t >= SPLIT])):
        R = np.array(s) - cost
        if len(R) < 30:
            out.append(f"{lab} {len(R)}건"); continue
        out.append(f"{lab} {len(R):6d}건 승률 {np.mean(R > 0) * 100:3.0f}% 거래당 {R.mean() * 100:+.3f}% (t {R.mean() / (R.std() / len(R) ** .5):+.1f}) 하루 {R.sum() / (365 if lab == '2024' else 335) * 100:+.2f}%")
    print(f"■ {name} [비용 {cost * 100:.2f}%]\n   " + "\n   ".join(out), flush=True)


def main():
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    p = out / "coin-1m.pkl.gz"
    D = pickle.load(gzip.open(p)) if p.exists() else fetch(out)
    agg = defaultdict(list)
    for coin, a in D.items():
        t, o, h, l, c, v, bv = a.T
        hh15 = roll(h, 15, np.max); ll15 = roll(l, 15, np.min); vm = roll(v, 60, np.mean)
        buy = np.where(v > 0, bv / np.maximum(v, 1e-9), 0.5)
        r5 = np.r_[np.zeros(5), c[5:] / c[:-5] - 1]
        pv = np.cumsum(c * v); vv = np.cumsum(v)
        vwap60 = np.r_[np.full(60, np.nan), (pv[60:] - pv[:-60]) / np.maximum(vv[60:] - vv[:-60], 1e-9)]
        prev_c = np.r_[c[0], c[:-1]]
        S = {
            "S1 15분 고점 돌파+거래량3배+매수세60%↑ 롱": (c > hh15) & (v > 3 * vm) & (buy > 0.6), "S1s 15분 저점 이탈+거래량3배+매도세 숏": (c < ll15) & (v > 3 * vm) & (buy < 0.4),
            "S2 1시간 평균단가 회복 롱": (prev_c < vwap60) & (c > vwap60) & (buy > 0.55), "S2s 평균단가 아래로 숏": (prev_c > vwap60) & (c < vwap60) & (buy < 0.45),
            "S3 5분 -1.5% 급락 뒤 양봉 롱(되돌림)": (r5 < -0.015) & (c > o), "S3s 5분 +1.5% 급등 뒤 음봉 숏(되돌림)": (r5 > 0.015) & (c < o),
            "S5 5분 +1% 급등 따라 롱(추격)": (r5 > 0.01) & (buy > 0.6), "S5s 5분 -1% 급락 따라 숏(추격)": (r5 < -0.01) & (buy < 0.4),
        }
        for name, sig in S.items():
            side = -1 if "숏" in name.split()[-1] else 1
            for tp, sl, hold in ((0.005, 0.005, 30), (0.01, 0.005, 60), (0.003, 0.003, 15)):
                agg[(name, tp, sl, hold)] += sim(a, sig, side, tp, sl, hold)
    for (name, tp, sl, hold), T in agg.items():
        for cost in (0.0014, 0.0010):
            rep(f"{name} 익절 {tp * 100:.1f}% 손절 {sl * 100:.1f}% 최대 {hold}분", sorted(T), cost)
    print("\n※ 0.00% 비용(수수료 0)일 때도 거래당 + 가 안 나오면 '방향을 맞히는 힘' 자체가 없는 것.")
    for (name, tp, sl, hold), T in agg.items():
        if tp == 0.005:
            rep(f"[수수료 0 가정] {name}", sorted(T), 0.0)


if __name__ == "__main__":
    main()

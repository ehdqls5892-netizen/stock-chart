"""코인 묶음 전략 계좌 시험 (매일 평가금 기준 = 낙폭 정확히 셈).
바구니 A 큰 코인 추세: BTC·ETH 가 50일선 위면 보유, 아래면 현금 (전날 종가로 판단 → 오늘 시가 근처 거래)
바구니 B CIS 돌파: 20일 신고가 + 거래량 1.5배 + BTC 50일선 위 → 다음날 시가 매수 / 전일 저가 깨면 팖, 칸 K개
바구니 C 급락 반등: 1시간봉 24시간 −15% 뒤 강한 양봉 → 다음 시간 시가 매수 / 손절 −5% · 최대 24시간, 칸 K개
비용 왕복 0.2%. 같은 시각 신호 순서는 무작위 → 여러 번 돌려 평균.
사용: python coin_combo.py coin-1h.pkl.gz
"""
import datetime as dt
import gzip
import pickle
import random
import sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from coin_trend import COST, bars, roll_max, sma  # noqa: E402

DAYS = 86400


def utc(y):
    return dt.datetime(y, 1, 1, tzinfo=dt.timezone.utc).timestamp()


def load(path):
    D = pickle.load(gzip.open(path))
    H = {k: {n: np.array([r[j] for r in v], dtype=float) for j, n in enumerate("tohlcv")} for k, v in D.items() if len(v) > 3000}
    DAY = {k: bars(v, DAYS) for k, v in D.items() if len(v) > 3000}
    for x in DAY.values():
        x["hh20"] = roll_max(x["h"], 20); x["vma20"] = sma(x["v"], 20); x["ma50"] = sma(x["c"], 50)
    return H, DAY


def trades_cis(DAY, bup):
    T = []
    for k, x in DAY.items():
        n = len(x["c"]); i = 60
        while i < n - 2:
            if not (x["c"][i] > x["hh20"][i] and x["v"][i] > 1.5 * x["vma20"][i] and bup.get(int(x["t"][i]), False)):
                i += 1; continue
            e = x["o"][i + 1]; j = i + 2; px = None
            while j < n:
                if x["l"][j] < x["l"][j - 1]:
                    px = min(x["l"][j - 1], x["o"][j]); break
                j += 1
            if px is None:
                j = n - 1; px = x["c"][j]
            T.append((x["t"][i + 1], x["t"][j], k, e, px))
            i = j + 1
    return T


def trades_c2(H):
    T = []
    for k, x in H.items():
        c, o, h, l, t = x["c"], x["o"], x["h"], x["l"], x["t"]
        n = len(c); i = 30
        drop = np.r_[np.full(24, 0.0), c[24:] / c[:-24] - 1]
        rg = h - l
        sig = (drop <= -0.15) & (c > o) & (rg > 0) & ((c - l) / np.where(rg > 0, rg, 1) >= 0.7)
        idx = np.flatnonzero(sig)
        last = -1
        for i in idx:
            if i <= last or i + 1 >= n:
                continue
            e = o[i + 1]; st = e * 0.95; px = None; j = i + 1
            while j < n and j <= i + 24:
                if l[j] <= st:
                    px = min(st, o[j]); break
                j += 1
            if px is None:
                j = min(j, n - 1); px = c[j]
            T.append((t[i + 1], t[j] + 3600, k, e, px))
            last = j
    return T


def sleeve_slots(T, K, DAY, seed):
    """칸 K개. 들어갈 때 바구니의 1/K. 매일 종가로 평가 → 날짜별 수익률."""
    rnd = random.Random(seed)
    T = sorted(T, key=lambda x: (x[0], rnd.random()))
    acc = []; openq = []
    for tr in T:
        openq = [x for x in openq if x > tr[0]]
        if len(openq) >= K:
            continue
        openq.append(tr[1]); acc.append(tr)
    R = defaultdict(float)                # 날 → 바구니 수익 (칸 비중 1/K, 단리 근사로 매일 합산)
    for t0, t1, k, e, px in acc:
        x = DAY[k]; d0 = int(t0 // DAYS * DAYS); d1 = int(t1 // DAYS * DAYS)
        i0 = np.searchsorted(x["t"], d0); i1 = np.searchsorted(x["t"], d1)
        prev = e * (1 + COST / 2)
        for i in range(i0, min(i1, len(x["t"]) - 1) + 1):
            cur = px * (1 - COST / 2) if i >= i1 else x["c"][i]
            R[int(x["t"][i])] += (cur / prev - 1) / K
            prev = cur
    return R


def sleeve_trend(DAY, coins=("BTC", "ETH")):
    R = defaultdict(float)
    for k in coins:
        x = DAY[k]; pos = False
        for i in range(51, len(x["c"])):
            want = x["c"][i - 1] > x["ma50"][i - 1]
            r = 0.0
            if want != pos:
                r -= COST / 2; pos = want
            if pos:
                r += x["c"][i] / x["c"][i - 1] - 1
            R[int(x["t"][i])] += r / len(coins)
    return R


def curve(R, days):
    eq = np.cumprod([1 + R.get(d, 0.0) for d in days])
    return eq


def summary(days, eq, a, b):
    days = np.array(days); s = (days >= utc(a)) & (days < utc(b + 1))
    e = eq[s]; e = e / e[0]; yrs = s.sum() / 365.25
    return (e[-1] ** (1 / yrs) - 1) * 100, (1 - e / np.maximum.accumulate(e)).max() * 100


def main():
    H, DAY = load(sys.argv[1])
    btc = DAY["BTC"]
    bup = {int(t): bool(c > m) for t, c, m in zip(btc["t"], btc["c"], btc["ma50"]) if not np.isnan(m)}
    days = [int(t) for t in btc["t"] if t >= utc(2019) + 60 * DAYS]
    A = sleeve_trend(DAY)
    Tb = trades_cis(DAY, bup); Tc = trades_c2(H)
    print(f"CIS 거래 {len(Tb)}건 · 급락반등 거래 {len(Tc)}건")
    seeds = range(12)
    Bs = [sleeve_slots(Tb, 8, DAY, s) for s in seeds]
    Cs = [sleeve_slots(Tc, 5, DAY, s) for s in seeds]
    combos = [("A 큰코인 추세만", (1, 0, 0)), ("B CIS 돌파만(8칸)", (0, 1, 0)), ("C 급락반등만(5칸)", (0, 0, 1)),
              ("A50 B50", (.5, .5, 0)), ("A40 B40 C20", (.4, .4, .2)), ("A50 B30 C20", (.5, .3, .2)), ("A60 B40", (.6, .4, 0))]
    per = [(2019, 2022), (2023, 2026), (2025, 2026)]
    print(f"{'':20s}" + "".join(f"{a % 100}~{b % 100}: 연수익/낙폭   " for a, b in per) + " 연도별")
    for name, (wa, wb, wc) in combos:
        res = []; yrs_ = defaultdict(list)
        for s in seeds:
            R = defaultdict(float)
            for d in days:
                R[d] = wa * A.get(d, 0) + wb * Bs[s].get(d, 0) + wc * Cs[s].get(d, 0)
            eq = curve(R, days)
            res.append([summary(days, eq, a, b) for a, b in per])
            for y in range(2019, 2027):
                yrs_[y].append(summary(days, eq, y, y)[0] if y > 2019 or True else 0)
        m = np.mean(res, axis=0)
        print(f"{name:20s}" + "".join(f"{c:+6.0f}% / {d:3.0f}%      " for c, d in m) + " " +
              " ".join(f"{y % 100}:{np.mean(v):+.0f}" for y, v in yrs_.items()))
    for a, b in per:
        c, d = summary(days, curve({int(t): r for t, r in zip(btc["t"][1:], btc["c"][1:] / btc["c"][:-1] - 1)}, days), a, b)
        print(f"참고 BTC 보유 {a}~{b}: 연 {c:+.0f}% 낙폭 {d:.0f}%")


if __name__ == "__main__":
    main()

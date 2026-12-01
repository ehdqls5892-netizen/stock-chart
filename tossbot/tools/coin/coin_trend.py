"""코인 추세 시험 (일봉·4시간봉, 1시간봉 자료로 만듦). 신호 다음 봉 시가에 삼 → 앞날 정보 안 씀.
- CIS 매매법: 20일 신고가 돌파 + 거래량 증가 → 진입 / 전일 저가 이탈 → 청산 (물타기 없음)
- 변형: 돌파 기간 10·20·55, 거래량 조건 유무, 청산(전일 저가·N일 저가·ATR 추적), 비트코인 추세 거름
- 기간 모멘텀: 매주 4주 수익 상위 K개 (비트코인 50일선 위일 때만)
- 숏(빌려 팔기) 대칭 시험: 20일 신저가 이탈
비용 왕복 0.2%. 고치는 기간 2019~2022 / 확인 2023~. 계좌는 동시 K개, 1/K씩.
사용: python coin_trend.py coin-1h.pkl.gz
"""
import datetime as dt
import gzip
import pickle
import sys
from collections import defaultdict

import numpy as np

COST = 0.002
SPLIT = dt.datetime(2023, 1, 1, tzinfo=dt.timezone.utc).timestamp()


def bars(rows, sec):
    a = np.array(rows, dtype=float)
    k = (a[:, 0] // sec).astype(np.int64)
    idx = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
    t = k[idx] * sec
    o = a[idx, 1]
    h = np.maximum.reduceat(a[:, 2], idx); l = np.minimum.reduceat(a[:, 3], idx)
    c = a[np.r_[idx[1:] - 1, len(a) - 1], 4]; v = np.add.reduceat(a[:, 5], idx)
    cnt = np.diff(np.r_[idx, len(a)])
    ok = cnt >= sec // 3600 * 0.8          # 빠진 시간 많은 봉 버림
    return dict(t=t[ok], o=o[ok], h=h[ok], l=l[ok], c=c[ok], v=v[ok])


def roll_max(x, w):
    out = np.full(len(x), np.nan)
    for i in range(w, len(x)):
        out[i] = x[i - w:i].max()
    return out


def roll_min(x, w):
    out = np.full(len(x), np.nan)
    for i in range(w, len(x)):
        out[i] = x[i - w:i].min()
    return out


def sma(x, w):
    cs = np.cumsum(np.r_[0, x]); out = np.full(len(x), np.nan)
    out[w - 1:] = (cs[w:] - cs[:-w]) / w
    return out


def atr(x, w=14):
    pc = np.r_[x["c"][0], x["c"][:-1]]
    tr = np.maximum(x["h"] - x["l"], np.maximum(abs(x["h"] - pc), abs(x["l"] - pc)))
    return sma(tr, w)


def stats(R):
    n = len(R)
    if n < 15:
        return f"{n:4d}건 (적음)"
    R = np.array(R); mu = R.mean(); sd = R.std(ddof=1)
    gl = -R[R < 0].sum()
    return f"{n:4d}건 승률 {np.mean(R > 0) * 100:3.0f}% 거래당 {mu * 100:+.2f}% (t {mu / (sd / n ** .5):+.1f}) PF {R[R > 0].sum() / gl if gl else 9:.2f}"


def port(T, K=5):
    T = sorted(T, key=lambda x: (x[0], hash((x[2], x[0])) % 997))
    eq = 1.0; peak = 1.0; mdd = 0.0; openq = []
    for t0, t1, k, r in T:
        openq = [x for x in openq if x > t0]
        if len(openq) >= K:
            continue
        openq.append(t1)
        eq *= 1 + r / K
        peak = max(peak, eq); mdd = max(mdd, 1 - eq / peak)
    if not T:
        return "거래 없음", 0, 0
    yrs = (max(x[1] for x in T) - T[0][0]) / 31557600
    cagr = (eq ** (1 / yrs) - 1) * 100 if yrs > 0.3 and eq > 0 else float("nan")
    return f"계좌 연 {cagr:+.1f}% 낙폭 {mdd * 100:.0f}%", cagr, mdd * 100


RES = []


def report(name, T, K=5):
    a = [x for x in T if x[0] < SPLIT]; b = [x for x in T if x[0] >= SPLIT]
    yr = defaultdict(list)
    for t0, _, _, r in T:
        yr[dt.datetime.fromtimestamp(t0, dt.timezone.utc).year].append(r)
    ys = " ".join(f"{y % 100}:{np.mean(v) * 100:+.1f}" for y, v in sorted(yr.items()) if len(v) >= 5)
    pa, ca, ma = port(a, K); pb, cb, mb = port(b, K)
    print(f"\n■ {name}\n  2019~22: {stats([x[3] for x in a])} | {pa}\n  2023~  : {stats([x[3] for x in b])} | {pb}\n  연도별 거래당: {ys}", flush=True)
    RES.append((name, ca, ma, cb, mb, len(a), len(b)))


def run(P, name, entry, exit_, side=1, K=5, hold=9999, coins=None):
    """entry(x,i)→True: i+1 시가 진입. exit_(x,i,j,e,st)→ (청산가 or None, 새 st)."""
    T = []
    for k, x in P.items():
        if coins and k not in coins:
            continue
        n = len(x["c"]); i = 60
        while i < n - 2:
            if not entry(x, i):
                i += 1; continue
            e = x["o"][i + 1]; st = None; j = i + 1; px = None
            while j < n:
                px, st = exit_(x, i, j, e, st)
                if px is not None or j - i >= hold:
                    break
                j += 1
            if px is None:
                j = min(j, n - 1); px = x["c"][j]
            r = (px / e - 1) * side - COST
            T.append((x["t"][i + 1], x["t"][j], k, r))
            i = j + 1 if j > i else i + 1
    report(name, T, K)
    return T


def main():
    D = pickle.load(gzip.open(sys.argv[1]))
    DAY = {k: bars(v, 86400) for k, v in D.items() if len(v) > 3000}
    H4 = {k: bars(v, 14400) for k, v in D.items() if len(v) > 3000}
    for S in (DAY, H4):
        for x in S.values():
            for w in (10, 20, 55):
                x[f"hh{w}"] = roll_max(x["h"], w); x[f"ll{w}"] = roll_min(x["l"], w)
            x["vma20"] = sma(x["v"], 20); x["ma50"] = sma(x["c"], 50); x["ma200"] = sma(x["c"], 200)
            x["atr"] = atr(x)
            x["ret28"] = np.r_[np.full(28, np.nan), x["c"][28:] / x["c"][:-28] - 1]
    btc = DAY["BTC"]
    bup = {int(t): (c > m) for t, c, m in zip(btc["t"], btc["c"], btc["ma50"]) if not np.isnan(m)}
    bup4 = {}
    for x in H4.values():
        for t in x["t"]:
            bup4[int(t)] = bup.get(int(t // 86400 * 86400) - 86400, False)   # 전날 마감 기준
    for x in DAY.values():
        x["bup"] = np.array([bup.get(int(t), False) for t in x["t"]])
    for x in H4.values():
        x["bup"] = np.array([bup4.get(int(t), False) for t in x["t"]])

    # 청산 규칙들
    def ex_prevlow(x, i, j, e, st):                      # 전일(직전 봉) 저가 이탈 → 그 값에 팖
        lv = x["l"][j - 1]
        if j > i + 1 and x["l"][j] < lv:
            return min(lv, x["o"][j]), st
        return None, st

    def ex_prevlow_close(x, i, j, e, st):               # 종가가 전일 저가 아래 마감 → 그 종가
        if j > i + 1 and x["c"][j] < x["l"][j - 1]:
            return x["c"][j], st
        return None, st

    def ex_ll(w):
        def f(x, i, j, e, st):
            lv = x[f"ll{w}"][j]
            if j > i + 1 and x["l"][j] < lv:
                return min(lv, x["o"][j]), st
            return None, st
        return f

    def ex_atr(m):
        def f(x, i, j, e, st):
            a = x["atr"][i]
            if st is None:
                st = e - m * a
            if x["l"][j] <= st:
                return min(st, x["o"][j]), st
            return None, max(st, x["c"][j] - m * a)
        return f

    def ent(w, vol=1.5, filt=False, ma=False):
        def f(x, i):
            if np.isnan(x[f"hh{w}"][i]) or x["c"][i] <= x[f"hh{w}"][i]:
                return False
            if vol and not (x["v"][i] > vol * x["vma20"][i]):
                return False
            if filt and not x["bup"][i]:
                return False
            if ma and not (x["c"][i] > x["ma200"][i]):
                return False
            return True
        return f

    print("=" * 20, "일봉 CIS (20일 신고가+거래량↑ / 전일 저가 이탈)")
    run(DAY, "CIS 원본: 20일 신고가 + 거래량 1.5배 → 전일 저가 이탈", ent(20), ex_prevlow)
    run(DAY, "CIS 종가 확인: 전일 저가 아래 '마감'해야 팖", ent(20), ex_prevlow_close)
    run(DAY, "CIS + 비트코인 50일선 위일 때만", ent(20, filt=True), ex_prevlow)
    run(DAY, "20일 신고가 (거래량 무관) → 전일 저가", ent(20, vol=0), ex_prevlow)
    run(DAY, "20일 신고가+거래량 → 10일 저가 이탈", ent(20), ex_ll(10))
    run(DAY, "20일 신고가+거래량 → ATR×3 추적", ent(20), ex_atr(3))
    run(DAY, "20일 신고가+거래량+BTC↑ → ATR×3 추적", ent(20, filt=True), ex_atr(3))
    run(DAY, "20일 신고가+거래량+BTC↑ → 10일 저가", ent(20, filt=True), ex_ll(10))
    run(DAY, "55일 신고가 (터틀) → 20일 저가", ent(55, vol=0), ex_ll(20))
    run(DAY, "55일 신고가+BTC↑ → 20일 저가", ent(55, vol=0, filt=True), ex_ll(20))
    run(DAY, "10일 신고가+거래량+BTC↑ → 전일 저가", ent(10, filt=True), ex_prevlow)

    print("\n" + "=" * 20, "4시간봉")
    run(H4, "4h 20봉 신고가+거래량 → 직전 봉 저가", ent(20), ex_prevlow)
    run(H4, "4h 20봉 신고가+거래량+BTC↑ → 직전 봉 저가", ent(20, filt=True), ex_prevlow)
    run(H4, "4h 20봉 신고가+거래량+BTC↑ → ATR×3", ent(20, filt=True), ex_atr(3))
    run(H4, "4h 55봉 신고가+BTC↑ → 20봉 저가", ent(55, vol=0, filt=True), ex_ll(20))

    print("\n" + "=" * 20, "숏 (빌려 팔기) 대칭: 20일 신저가 이탈")

    def ent_s(w, filt=True):
        def f(x, i):
            return (not np.isnan(x[f"ll{w}"][i]) and x["c"][i] < x[f"ll{w}"][i] and x["v"][i] > 1.5 * x["vma20"][i]
                    and (not filt or not x["bup"][i]))
        return f

    def ex_prevhigh(x, i, j, e, st):
        hv = x["h"][j - 1]
        if j > i + 1 and x["h"][j] > hv:
            return max(hv, x["o"][j]), st
        return None, st
    run(DAY, "숏: 20일 신저가+거래량+BTC↓ → 전일 고가 돌파 시 갚음", ent_s(20), ex_prevhigh, side=-1)
    run(H4, "숏 4h: 20봉 신저가+거래량+BTC↓ → 직전 봉 고가", ent_s(20), ex_prevhigh, side=-1)

    print("\n" + "=" * 20, "주간 모멘텀 (매주 월 0시 4주 수익 상위 K, 1주 보유)")
    for K, filt in ((3, True), (5, True), (5, False)):
        T = []
        ts = sorted({int(t) for t in btc["t"] if dt.datetime.fromtimestamp(int(t), dt.timezone.utc).weekday() == 0})
        for t in ts:
            if filt and not bup.get(t - 86400, False):
                continue
            sc = []
            for k, x in DAY.items():
                i = np.searchsorted(x["t"], t) - 1
                if i < 30 or i + 8 >= len(x["t"]) or x["t"][i + 1] != t or np.isnan(x["ret28"][i]):
                    continue
                sc.append((x["ret28"][i], k, i))
            sc.sort(reverse=True)
            for _, k, i in sc[:K]:
                x = DAY[k]
                T.append((x["t"][i + 1], x["t"][i + 7], k, x["c"][i + 7] / x["o"][i + 1] - 1 - COST))
        report(f"주간 모멘텀 상위 {K}{' (BTC 50일선 위만)' if filt else ''}", T, K)

    print("\n" + "=" * 20, "참고: 보유만")
    for k in ("BTC", "ETH"):
        x = DAY[k]
        for lab, cond in (("2019~22", x["t"] < SPLIT), ("2023~", x["t"] >= SPLIT)):
            c = x["c"][cond]; yrs = len(c) / 365.25
            dd = (1 - c / np.maximum.accumulate(c)).max()
            print(f"  {k} 보유 {lab}: 연 {((c[-1] / c[0]) ** (1 / yrs) - 1) * 100:+.1f}% 낙폭 {dd * 100:.0f}%")
    x = DAY["BTC"]
    for lab, cond in (("2019~22", x["t"] < SPLIT), ("2023~", x["t"] >= SPLIT)):
        c = x["c"][cond]; m = x["ma50"][cond]; eq = [1.0]
        for i in range(1, len(c)):
            eq.append(eq[-1] * (c[i] / c[i - 1] if (not np.isnan(m[i - 1]) and c[i - 1] > m[i - 1]) else 1))
        eq = np.array(eq); yrs = len(c) / 365.25
        print(f"  BTC 50일선 위만 보유 {lab}: 연 {(eq[-1] ** (1 / yrs) - 1) * 100:+.1f}% 낙폭 {(1 - eq / np.maximum.accumulate(eq)).max() * 100:.0f}%")


if __name__ == "__main__":
    main()

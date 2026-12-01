"""영상(Vembit AI Desk)에서 Claude가 써준 전략을 코인에 그대로 시험.
롱: 종가>EMA200, EMA20>EMA50, ADX>20, 종가>VWAP(24봉), RSI가 45를 위로 뚫음
숏: 반대 (종가<EMA200, EMA20<EMA50, ADX>20, 종가<VWAP, RSI가 55를 아래로 뚫음)
청산: 롱은 종가<EMA50 또는 RSI>75 / 숏은 종가>EMA50 또는 RSI<25, 손절 0.8% · 익절 1.6%
다음 봉 시가 진입. 비용 왕복 0.2%(업비트 시장가 수준) / 0.1%(지정가) 둘 다.
사용: python coin_vembit.py coin-1h.pkl.gz [coin-1m.pkl.gz]
"""
import datetime as dt
import gzip
import pickle
import sys

import numpy as np

SPLIT = dt.datetime(2023, 1, 1, tzinfo=dt.timezone.utc).timestamp()


def ema(x, n):
    a = 2 / (n + 1); out = np.empty_like(x); out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rsi(c, n=14):
    d = np.diff(c, prepend=c[0]); g = np.maximum(d, 0); l = np.maximum(-d, 0)
    ag = np.empty_like(c); al = np.empty_like(c); ag[0] = al[0] = 0
    for i in range(1, len(c)):
        ag[i] = (ag[i - 1] * (n - 1) + g[i]) / n; al[i] = (al[i - 1] * (n - 1) + l[i]) / n
    return 100 - 100 / (1 + ag / np.maximum(al, 1e-12))


def adx(h, l, c, n=14):
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    up = np.r_[0, h[1:] - h[:-1]]; dn = np.r_[0, l[:-1] - l[1:]]
    pdm = np.where((up > dn) & (up > 0), up, 0); mdm = np.where((dn > up) & (dn > 0), dn, 0)
    def w(x):
        o = np.empty_like(x); o[0] = x[0]
        for i in range(1, len(x)):
            o[i] = o[i - 1] - o[i - 1] / n + x[i]
        return o
    atr = w(tr); pdi = 100 * w(pdm) / np.maximum(atr, 1e-12); mdi = 100 * w(mdm) / np.maximum(atr, 1e-12)
    dx = 100 * abs(pdi - mdi) / np.maximum(pdi + mdi, 1e-12)
    return ema(dx, 2 * n - 1)


def run(t, o, h, l, c, v, sl=0.008, tp=0.016):
    e20, e50, e200 = ema(c, 20), ema(c, 50), ema(c, 200)
    r = rsi(c); a = adx(h, l, c)
    pv = np.cumsum(c * v); vv = np.cumsum(v); W = 24
    vw = np.r_[np.full(W, np.nan), (pv[W:] - pv[:-W]) / np.maximum(vv[W:] - vv[:-W], 1e-12)]
    rp = np.r_[50, r[:-1]]
    L = (c > e200) & (e20 > e50) & (a > 20) & (c > vw) & (rp < 45) & (r >= 45)
    S = (c < e200) & (e20 < e50) & (a > 20) & (c < vw) & (rp > 55) & (r <= 55)
    T = []; n = len(c); i = 250
    while i < n - 2:
        side = 1 if L[i] else -1 if S[i] else 0
        if not side:
            i += 1; continue
        e = o[i + 1]; j = i + 1; px = None
        while j < n:
            if side > 0:
                if l[j] <= e * (1 - sl): px = min(e * (1 - sl), o[j]); break
                if h[j] >= e * (1 + tp): px = max(e * (1 + tp), o[j]); break
                if c[j] < e50[j] or r[j] > 75: px = c[j]; break
            else:
                if h[j] >= e * (1 + sl): px = max(e * (1 + sl), o[j]); break
                if l[j] <= e * (1 - tp): px = min(e * (1 - tp), o[j]); break
                if c[j] > e50[j] or r[j] < 25: px = c[j]; break
            j += 1
        if px is None:
            j = n - 1; px = c[j]
        T.append((t[i + 1], side, (px / e - 1) * side))
        i = j + 1
    return T


def rep(name, T, split):
    for cost in (0.002, 0.001):
        for lab, sd in (("롱", 1), ("숏", -1)):
            for per, f in (("앞 기간", lambda x: x < split), ("뒤 기간", lambda x: x >= split)):
                R = np.array([r for tt, s, r in T if s == sd and f(tt)]) - cost
                if len(R) < 20:
                    continue
                gl = -R[R < 0].sum()
                print(f"  {name} {lab} {per} 비용{cost * 100:.1f}%: {len(R):5d}건 승률 {np.mean(R > 0) * 100:.0f}% 거래당 {R.mean() * 100:+.3f}% PF {R[R > 0].sum() / gl if gl else 9:.2f}")


def main():
    D = pickle.load(gzip.open(sys.argv[1]))
    T = []
    for k, rows in D.items():
        a = np.array(rows, dtype=float)
        if len(a) < 3000:
            continue
        T += run(*a.T)
    print("■ 1시간봉 · 40개 코인 · 2019~2022 / 2023~")
    rep("1h", T, SPLIT)
    if len(sys.argv) > 2:
        M = pickle.load(gzip.open(sys.argv[2])); T = []
        for k, a in M.items():
            k15 = (a[:, 0] // 900).astype(np.int64)
            idx = np.flatnonzero(np.r_[True, k15[1:] != k15[:-1]])
            t = k15[idx] * 900; o = a[idx, 1]
            h = np.maximum.reduceat(a[:, 2], idx); l = np.minimum.reduceat(a[:, 3], idx)
            c = a[np.r_[idx[1:] - 1, len(a) - 1], 4]; v = np.add.reduceat(a[:, 5], idx)
            T += run(t, o, h, l, c, v)
        print("■ 15분봉(영상과 같음) · BTC·ETH·XRP·SOL·DOGE · 2024 / 2025~")
        rep("15m", T, dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc).timestamp())


if __name__ == "__main__":
    main()

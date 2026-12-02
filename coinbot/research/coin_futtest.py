"""선물 '쏠림' 자료가 돌파 매수(CIS)·급락 반등을 거르는 데 도움 되나?
진입 직전에 알 수 있었던 값만 씀: 직전 24시간 평균 펀딩비, 직전 날 미결제약정 7일 변화, 롱숏 비율.
구간별로 거래당 수익을 고치는/확인 기간 나눠 비교.
사용: python coin_futtest.py coin-1h.pkl.gz coin-fut.pkl.gz
"""
import bisect
import datetime as dt
import gzip
import pickle
import sys

import numpy as np

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import coin_combo as CB  # noqa: E402
from coin_trend import COST, SPLIT  # noqa: E402


def fund_before(F, coin, t, hours=24):
    v = F.get(coin)
    if not v:
        return None
    ts = [x[0] for x in v]
    j = bisect.bisect_left(ts, t)
    xs = [r for s, r in v[max(0, j - 6):j] if s >= t - hours * 3600]
    return sum(xs) / len(xs) if xs else None


def table(name, T, key, cuts, labels):
    print(f"\n■ {name}")
    for lo, hi, lab in zip(cuts[:-1], cuts[1:], labels):
        for per, cond in (("19~22", lambda t: t < SPLIT), ("23~", lambda t: t >= SPLIT)):
            R = [r for t, r, v in T if v is not None and lo <= v < hi and cond(t)]
            if len(R) >= 10:
                R = np.array(R)
                print(f"  {lab:22s} {per:6s} {len(R):4d}건 거래당 {R.mean() * 100:+.2f}% 승률 {np.mean(R > 0) * 100:.0f}%")
            else:
                print(f"  {lab:22s} {per:6s} {len(R):4d}건")
    R = [r for t, r, v in T if v is None]
    if R:
        print(f"  {'자료 없음':22s}        {len(R):4d}건 거래당 {np.mean(R) * 100:+.2f}%")


def main():
    H, DAY = CB.load(sys.argv[1])
    FU = pickle.load(gzip.open(sys.argv[2]))
    F, M = FU["fund"], FU["met"]
    btc = DAY["BTC"]
    bup = {int(t): bool(c > m) for t, c, m in zip(btc["t"], btc["c"], btc["ma50"]) if not np.isnan(m)}
    Tb = CB.trades_cis(DAY, bup); Tc = CB.trades_c2(H)
    ret = lambda e, px: px / e - 1 - COST  # noqa: E731
    cuts = [-1, 0, 0.0001, 0.0003, 0.0006, 1]
    labs = ["음수(숏 쏠림)", "0~0.01%", "0.01~0.03%(보통)", "0.03~0.06%", "0.06%↑(롱 과열)"]
    table("CIS 돌파: 그 코인 직전 24시간 펀딩비", [(t0, ret(e, px), fund_before(F, k, t0)) for t0, t1, k, e, px in Tb], None, cuts, labs)
    table("CIS 돌파: BTC 직전 24시간 펀딩비", [(t0, ret(e, px), fund_before(F, "BTC", t0)) for t0, t1, k, e, px in Tb], None, cuts, labs)
    table("급락 반등: 그 코인 직전 24시간 펀딩비", [(t0, ret(e, px), fund_before(F, k, t0)) for t0, t1, k, e, px in Tc], None, cuts, labs)
    # 미결제약정 7일 변화 · 롱숏비 (큰 코인, 2021-12~)
    def met_at(coin, t):
        v = M.get(coin)
        if not v:
            return None
        ts = [x[0] for x in v]
        j = bisect.bisect_left(ts, t - 86400)          # 전날 자료까지만
        if j < 8 or j > len(v):
            return None
        return v[j - 1], v[j - 8]
    T1 = []; T2 = []
    for t0, t1, k, e, px in Tb:
        m = met_at(k, t0)
        if m:
            T1.append((t0, ret(e, px), m[0][1] / m[1][1] - 1 if m[1][1] else None))
            T2.append((t0, ret(e, px), m[0][3]))
    table("CIS 돌파(큰 코인): 미결제약정 7일 변화", T1, None, [-9, -0.1, 0, 0.1, 0.3, 99], ["−10%↓", "−10~0%", "0~+10%", "+10~30%", "+30%↑(빚투 급증)"])
    table("CIS 돌파(큰 코인): 전체 계좌 롱숏 비율", T2, None, [0, 1, 1.5, 2, 3, 99], ["1 미만(숏 많음)", "1~1.5", "1.5~2", "2~3", "3↑(롱 쏠림)"])
    # A 바구니: BTC 펀딩 과열 때 50일선 보유 결과
    x = DAY["BTC"]; rows = []
    for i in range(51, len(x["c"]) - 1):
        if x["c"][i - 1] > x["ma50"][i - 1]:
            rows.append((x["t"][i], x["c"][i] / x["c"][i - 1] - 1, fund_before(F, "BTC", int(x["t"][i]))))
    table("A 바구니(BTC 50일선 위 보유일): BTC 펀딩비별 그날 수익", rows, None, cuts, labs)


if __name__ == "__main__":
    main()

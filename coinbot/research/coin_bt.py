"""코인 단타 시험 (1시간봉). 신호가 나온 봉 마감 뒤 다음 봉 시가에 삼 → 앞날 정보 안 씀.
비용: 수수료 0.05%×2 + 미끄러짐 0.05%×2 = 왕복 0.2% (업비트 기본 수수료 기준, 넉넉히).
고치는 기간 2019~2022 / 확인 기간 2023~ 로 나눠 봄. 결과는 '거래당 평균'(운에 안 흔들림)과 '계좌'(동시 최대 5개) 둘 다.
사용: python coin_bt.py coin-1h.pkl.gz
"""
import datetime as dt
import gzip
import math
import pickle
import sys
from collections import defaultdict

COST = 0.002
SPLIT = dt.datetime(2023, 1, 1).timestamp()
D = pickle.load(gzip.open(sys.argv[1]))


def prep(rows):
    t = [r[0] for r in rows]; o = [r[1] for r in rows]; h = [r[2] for r in rows]; l = [r[3] for r in rows]
    c = [r[4] for r in rows]; v = [r[5] for r in rows]
    n = len(c)
    ma200 = [None] * n; s = 0.0
    for i in range(n):
        s += c[i]
        if i >= 200:
            s -= c[i - 200]
        if i >= 199:
            ma200[i] = s / 200
    rsi = [None] * n; ag = al = 0.0
    for i in range(1, n):
        ch = c[i] - c[i - 1]; g, lo = max(ch, 0), max(-ch, 0)
        if i <= 14:
            ag += g / 14; al += lo / 14
        else:
            ag = (ag * 13 + g) / 14; al = (al * 13 + lo) / 14
        if i >= 14:
            rsi[i] = 100 - 100 / (1 + ag / al) if al > 0 else 100
    return dict(t=t, o=o, h=h, l=l, c=c, v=v, ma200=ma200, rsi=rsi, n=n)


P = {k: prep(v) for k, v in D.items() if len(v) > 500}
btc = P["BTC"]
btc_up = {btc["t"][i]: (btc["ma200"][i] is not None and btc["c"][i] > btc["ma200"][i]) for i in range(btc["n"])}


def sim(name, sig, stop=0.03, take=None, trail=None, hold=24, coins=None, stop_fn=None):
    """sig(x, i) → True 면 i+1 시가에 삼. 겹치는 거래 없음(코인마다 한 번에 하나)."""
    T = []
    for k, x in P.items():
        if coins and k not in coins:
            continue
        n, o, h, l, c, t = x["n"], x["o"], x["h"], x["l"], x["c"], x["t"]
        i = 250
        while i < n - 2:
            if not sig(x, i):
                i += 1
                continue
            e = o[i + 1] * 1.0
            st = stop_fn(x, i) if stop_fn else e * (1 - stop)
            if st >= e:
                i += 1
                continue
            hi = e; px = None; j = i + 1
            while j < n and j <= i + hold:
                if l[j] <= st:
                    px = min(st, o[j]); break
                if take and h[j] >= e * (1 + take):
                    px = max(e * (1 + take), o[j]); break
                hi = max(hi, h[j])
                if trail:
                    st = max(st, hi * (1 - trail))
                j += 1
            if px is None:
                j = min(j, n - 1); px = c[j]
            T.append((t[i + 1], t[j], k, px / e - 1 - COST))
            i = j + 1
    report(name, T)
    return T


def stats(R):
    n = len(R)
    if n < 20:
        return f"{n:5d}건 (적음)"
    mu = sum(R) / n; sd = (sum((r - mu) ** 2 for r in R) / (n - 1)) ** .5
    gp = sum(r for r in R if r > 0); gl = -sum(r for r in R if r < 0)
    return f"{n:5d}건 승률 {sum(r > 0 for r in R) / n * 100:3.0f}% 거래당 {mu * 100:+.2f}% (t {mu / (sd / n ** .5):+.1f}) PF {gp / gl if gl else 9:.2f}"


def port(T, K=5):
    """동시 최대 K개, 들어갈 때 계좌의 1/K 씩. 연 수익·최대 낙폭."""
    T = sorted(T, key=lambda x: (x[0], hash((x[2], x[0])) % 997))   # 같은 시각 신호는 섞어서 고름 (빨리 끝난=손절 거래만 고르는 치우침 방지)
    eq = 1.0; peak = 1.0; mdd = 0.0; openq = []
    for t0, t1, k, r in T:
        openq = [x for x in openq if x[0] > t0]
        if len(openq) >= K:
            continue
        openq.append((t1, r))
        eq *= 1 + r / K
        peak = max(peak, eq); mdd = max(mdd, 1 - eq / peak)
    if not T:
        return "거래 없음"
    yrs = (T[-1][1] - T[0][0]) / 31557600
    cagr = (eq ** (1 / yrs) - 1) * 100 if yrs > 0.3 and eq > 0 else float("nan")
    return f"계좌 연 {cagr:+.1f}% 최대낙폭 {mdd * 100:.0f}%"


def report(name, T):
    a = [r for t0, _, _, r in T if t0 < SPLIT]; b = [r for t0, _, _, r in T if t0 >= SPLIT]
    yr = defaultdict(list)
    for t0, _, _, r in T:
        yr[dt.datetime.fromtimestamp(t0, dt.timezone.utc).year].append(r)
    ys = " ".join(f"{y % 100}:{sum(v) / len(v) * 100:+.2f}" for y, v in sorted(yr.items()) if len(v) >= 10)
    pa = port([x for x in T if x[0] < SPLIT]); pb = port([x for x in T if x[0] >= SPLIT])
    print(f"\n■ {name}\n  2019~22: {stats(a)} | {pa}\n  2023~  : {stats(b)} | {pb}\n  연도별 거래당: {ys}", flush=True)


def hh(x, i, w):
    return max(x["h"][i - w:i])


def ll(x, i, w):
    return min(x["l"][i - w:i])


def avgv(x, i, w=24):
    return sum(x["v"][i - w:i]) / w or 1e-9


def up(x, i):
    return x["ma200"][i] is not None and x["c"][i] > x["ma200"][i] and btc_up.get(x["t"][i], False)


def green_strong(x, i, top=0.8):
    rg = x["h"][i] - x["l"][i]
    return x["c"][i] > x["o"][i] and rg > 0 and (x["c"][i] - x["l"][i]) / rg >= top


print("코인", len(P), "개 · 1시간봉 · 왕복 비용 0.2%")
# ── 돌파 (추세 따라가기) ──
sim("A1 24시간 신고가 돌파 + 거래대금 2배 (손절 3%·추적 3%·최대 24시간)",
    lambda x, i: x["c"][i] > hh(x, i, 24) and x["v"][i] > 2 * avgv(x, i), stop=0.03, trail=0.03)
sim("A2 A1 + 비트코인·그 코인 200시간선 위 (상승장만)",
    lambda x, i: up(x, i) and x["c"][i] > hh(x, i, 24) and x["v"][i] > 2 * avgv(x, i), stop=0.03, trail=0.03)
sim("A3 A2 짧게: 손절 2%·익절 3%·최대 6시간",
    lambda x, i: up(x, i) and x["c"][i] > hh(x, i, 24) and x["v"][i] > 2 * avgv(x, i), stop=0.02, take=0.03, hold=6)
sim("A4 72시간 신고가 돌파 + 거래대금 3배 + 상승장 (손절 4%·추적 5%·최대 48시간)",
    lambda x, i: up(x, i) and x["c"][i] > hh(x, i, 72) and x["v"][i] > 3 * avgv(x, i), stop=0.04, trail=0.05, hold=48)
# ── 눌림·과매도 ──
sim("B1 상승장 중 1시간 RSI 25 아래 눌림 (익절 2%·손절 4%·최대 12시간)",
    lambda x, i: up(x, i) and x["rsi"][i] is not None and x["rsi"][i] < 25, stop=0.04, take=0.02, hold=12)
sim("B2 RSI 20 아래 (조건 없음, 익절 3%·손절 5%·최대 24시간)",
    lambda x, i: x["rsi"][i] is not None and x["rsi"][i] < 20, stop=0.05, take=0.03, hold=24)
sim("C2 24시간 -15% 급락 뒤 강한 양봉 (최대 24시간·손절 5%) ← 2026-12-01 유일하게 두 기간 모두 통과",
    lambda x, i: x["c"][i] / x["c"][i - 24] - 1 <= -0.15 and green_strong(x, i, 0.7), stop=0.05, hold=24)
sim("C1 24시간 -10% 급락 뒤 강한 양봉 (최대 24시간·손절 5%)",
    lambda x, i: x["c"][i] / x["c"][i - 24] - 1 <= -0.10 and green_strong(x, i, 0.7), stop=0.05, hold=24)
# ── 캔들 모양 ──


def engulf(x, i):
    o, c = x["o"], x["c"]
    return c[i - 1] < o[i - 1] and c[i] > o[i] and o[i] <= c[i - 1] and c[i] >= o[i - 1] and x["c"][i] <= ll(x, i, 48) * 1.03


def hammer(x, i):
    o, h, l, c = x["o"][i], x["h"][i], x["l"][i], x["c"][i]
    body = abs(c - o); lw = min(o, c) - l; uw = h - max(o, c)
    return body > 0 and lw >= 2 * body and uw <= body and l <= ll(x, i, 48) * 1.02


def soldiers(x, i):
    o, c, v = x["o"], x["c"], x["v"]
    return all(c[i - k] > o[i - k] and green_strong(x, i - k, 0.7) for k in range(3)) and c[i] > c[i - 1] > c[i - 2] and v[i] > v[i - 1] > v[i - 2]


sim("D1 바닥(48시간 저점 근처) 상승 장악형 양봉 (손절 패턴 저점·익절 3%·최대 12시간)",
    engulf, take=0.03, hold=12, stop_fn=lambda x, i: min(x["l"][i], x["l"][i - 1]) * 0.995)
sim("D2 D1 + 상승장만", lambda x, i: up(x, i) and engulf(x, i), take=0.03, hold=12, stop_fn=lambda x, i: min(x["l"][i], x["l"][i - 1]) * 0.995)
sim("D3 바닥 망치형 (아래꼬리 몸통 2배↑, 손절 꼬리 끝·익절 3%·최대 12시간)",
    hammer, take=0.03, hold=12, stop_fn=lambda x, i: x["l"][i] * 0.995)
sim("D4 적삼병 (강한 양봉 3개 연속·거래대금 늘어남, 손절 3%·추적 3%·최대 24시간)",
    soldiers, stop=0.03, trail=0.03)
sim("D5 적삼병 + 상승장", lambda x, i: up(x, i) and soldiers(x, i), stop=0.03, trail=0.03)
sim("E1 거래대금 4배 폭발 + 고가 마감 양봉 (손절 2%·최대 6시간)",
    lambda x, i: x["v"][i] > 4 * avgv(x, i) and green_strong(x, i, 0.8), stop=0.02, hold=6)
sim("E2 E1 + 상승장", lambda x, i: up(x, i) and x["v"][i] > 4 * avgv(x, i) and green_strong(x, i, 0.8), stop=0.02, hold=6)


# ── 시간대 ──
def at_hour(hr):
    return lambda x, i: dt.datetime.fromtimestamp(x["t"][i + 1], dt.timezone.utc).hour == hr if i + 1 < x["n"] else False


sim("F1 비트·이더 미국장 시간 보유 (한국 22시 매수 → 다음 날 6시 매도)", at_hour(13), stop=0.05, hold=8, coins={"BTC", "ETH"})
sim("F2 비트·이더 아시아 시간 보유 (한국 9시 → 17시)", at_hour(0), stop=0.05, hold=8, coins={"BTC", "ETH"})

# ── 참고: 하루봉 스윙 추세 (단타 아님) ──
DD = {}
for k, x in P.items():
    days = defaultdict(list)
    for i in range(x["n"]):
        days[x["t"][i] // 86400].append(i)
    rows = []
    for d_ in sorted(days):
        ix = days[d_]
        if len(ix) < 20:
            continue
        rows.append((d_ * 86400, x["o"][ix[0]], max(x["h"][j] for j in ix), min(x["l"][j] for j in ix), x["c"][ix[-1]], sum(x["v"][j] for j in ix)))
    DD[k] = rows
TD = []
for k, rows in DD.items():
    i = 30
    while i < len(rows) - 1:
        c = rows[i][4]
        if c > max(r[2] for r in rows[i - 20:i]) and (k != "BTC" or True):
            e = rows[i + 1][1]; st = e * 0.90; j = i + 1; px = None
            while j < len(rows):
                if rows[j][3] <= st:
                    px = min(st, rows[j][1]); break
                ma10 = sum(r[4] for r in rows[j - 9:j + 1]) / 10
                if rows[j][4] < ma10:
                    px = rows[j][4]; break
                j += 1
            if px is None:
                j = len(rows) - 1; px = rows[j][4]
            TD.append((rows[i + 1][0], rows[j][0], k, px / e - 1 - COST))
            i = j + 1
        else:
            i += 1
report("G1 [참고·스윙] 20일 신고가 돌파 → 10일선 아래 마감 때 매도 (손절 10%)", TD)
b = DD["BTC"]
for lbl, t0, t1 in (("2019~22", None, SPLIT), ("2023~", SPLIT, None)):
    s = [r for r in b if (t0 is None or r[0] >= t0) and (t1 is None or r[0] < t1)]
    if len(s) < 30:
        continue
    yrs = (s[-1][0] - s[0][0]) / 31557600
    print(f"  [참고] 비트코인 그냥 들고 있기 {lbl}: 연 {((s[-1][4] / s[0][1]) ** (1 / yrs) - 1) * 100:+.1f}%")

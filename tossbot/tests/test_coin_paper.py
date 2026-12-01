"""코인 연습 기록: 가짜 체결로 신호·익절·손절·기록 확인 (인터넷 안 씀)."""
import json
import tempfile
from pathlib import Path

import bot.coin_paper as CP

CP.ROOT = Path(tempfile.mkdtemp())
seq = [0]


def ticks(t0, prices, buy=True, vol=0.01):
    out = []
    for k, p in enumerate(prices):
        seq[0] += 1
        out.append({"sequential_id": seq[0], "timestamp": (t0 + k) * 1000, "trade_price": p, "trade_volume": vol,
                    "ask_bid": "BID" if buy else "ASK"})
    return out


P = CP.Paper(get=lambda u, p: [])
m = P.mk["KRW-BTC"]
t = 1_800_000_000
# 10분 동안 조용히 옆으로 (100만원 근처)
m.add_ticks(ticks(t, [1_000_000 + (k % 5) * 100 for k in range(600)], buy=True, vol=0.001))
assert not [s for s in CP.signals(m) if s[0] == "S1"], CP.signals(m)
# 60초 동안 강한 매수 + 거래량 폭발 + 5분 고점 돌파
m.add_ticks(ticks(t + 600, [1_001_000 + k * 200 for k in range(60)], buy=True, vol=0.05))
sg = CP.signals(m)
assert ("S1", "L") in sg, sg
P.step(now_s=t + 660)
assert ("KRW-BTC", "S1") in P.pos
e = P.pos[("KRW-BTC", "S1")]["e"]
# +0.6% 닿으면 익절 기록
m.add_ticks(ticks(t + 661, [e * 1.0065], buy=True))
P.step(now_s=t + 661)
assert ("KRW-BTC", "S1") not in P.pos
rec = [json.loads(x) for f in (CP.ROOT / "logs" / "coinpaper").glob("*.jsonl") for x in f.read_text().splitlines()]
assert rec and rec[-1]["why"] == "익절" and abs(rec[-1]["ret"] - (0.6 - 0.14)) < 1e-6, rec
# 숏 손절: 가격이 숏 진입가보다 0.3% 오르면 손절
P.pos[("KRW-ETH", "S1")] = dict(side="S", e=100.0, t0=t, pk=0.0)
P.manage(("KRW-ETH", "S1"), 100.31, t + 5)
rec = [json.loads(x) for f in (CP.ROOT / "logs" / "coinpaper").glob("*.jsonl") for x in f.read_text().splitlines()]
assert rec[-1]["why"] == "손절" and rec[-1]["side"] == "S" and rec[-1]["ret"] < 0, rec[-1]
txt = CP.report(7)
assert "돌파+매수세 롱: 1건" in txt and "돌파+매수세 숏: 1건" in txt, txt
print(txt)
print("✅ 코인 연습 기록 시험 통과")

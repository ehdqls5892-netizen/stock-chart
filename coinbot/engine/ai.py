"""AI 확인(VET): 매수할 때 Claude(Opus)에게 뉴스+차트로 찬반을 물어 '기록만' 함. 막지는 않음.
30건 넘게 쌓이면 AI 찬성/반대 거래 성적을 비교해서 쓸지 정함. 키: coinbot/.env 의 ANTHROPIC_API_KEY."""
import json
import os
import re

import requests

from . import market

LAST_ERR = None


def call(prompt: str, model: str) -> dict:
    global LAST_ERR
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key:
        LAST_ERR = "no-key"
        return {}
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=90,
                          headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                          json={"model": model, "max_tokens": 600, "messages": [{"role": "user", "content": prompt}]})
        js = r.json()
        if r.status_code != 200:
            LAST_ERR = "credit" if "credit balance" in str(js) else f"http {r.status_code}"
            return {}
        LAST_ERR = None
        txt = "".join(c.get("text", "") for c in js.get("content", []) if c.get("type") == "text")
        m = re.search(r"\{.*\}", txt, re.S)
        return json.loads(m.group(0)) if m else {}
    except Exception as e:
        LAST_ERR = type(e).__name__
        return {}


def vet(coin, way, why, facts, caller=None):
    heads = market.news(coin)
    prompt = (f"너는 15년차 코인 트레이더. 자동매매가 업비트 {coin} 을(를) 사려고 함. 방식: {way} ({why}).\n"
              f"차트 사실: {facts}\n최근 24시간 뉴스 제목:\n" + "\n".join(f"- {h}" for h in heads) +
              "\n상장폐지·해킹·거래정지·대규모 물량 해제 같은 큰 악재가 있으면 no. 그 외엔 차트 규칙을 존중해 yes 쪽으로. "
              'JSON 만: {"vote":"yes"|"no","conf":0~1,"why":"한 줄"}')
    model = os.getenv("COIN_AI_MODEL", "").strip() or "claude-opus-5-5"
    d = (caller or call)(prompt, model) or {}
    return dict(vote=d.get("vote"), conf=d.get("conf"), why=str(d.get("why", ""))[:120], n_news=len(heads),
                err=None if d else LAST_ERR)

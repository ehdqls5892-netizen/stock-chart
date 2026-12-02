"""코인봇 혼자 업데이트: GitHub 의 coinbot 폴더만 받아서 → 시험 통과하면 → 바꾸고 다시 켜짐(systemd 가 자동으로 다시 켬).
주식 로봇(tossbot)은 건드리지 않음. 기록(data/)·키(.env)는 그대로."""
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

import requests

from .config import REPO, ROOT, version

KEEP = {"data", ".env", ".version", ".venv"}
TESTS = ["tests.test_trader", "tests.test_lab", "tests.test_web"]
STATE = {"running": False, "msg": "", "t": 0}


def latest():
    try:
        r = requests.get(f"https://api.github.com/repos/{REPO}/commits", params={"path": "coinbot", "per_page": 1}, timeout=20)
        return r.json()[0]["sha"][:7]
    except Exception:
        return None


def _apply(sha: str, notify):
    STATE.update(running=True, msg="내려받는 중…", t=time.time())
    tmp = Path(tempfile.mkdtemp())
    try:
        r = requests.get(f"https://codeload.github.com/{REPO}/tar.gz/refs/heads/main", timeout=120)
        tf = tarfile.open(fileobj=io.BytesIO(r.content), mode="r:gz")
        try:
            tf.extractall(tmp, filter="data")
        except TypeError:                      # 옛 파이썬
            tf.extractall(tmp)
        src = next(tmp.glob("*/coinbot"))
        STATE["msg"] = "새 버전 시험 중…"
        env = dict(os.environ, COIN_DATA=str(tmp / "testdata"))
        for t in TESTS:
            if not (src / "tests" / (t.split(".")[1] + ".py")).exists():
                continue
            p = subprocess.run([sys.executable, "-m", t], cwd=src, env=env, capture_output=True, text=True, timeout=300)
            if p.returncode != 0:
                STATE.update(running=False, msg=f"❌ 새 버전이 시험({t})을 통과 못 해서 지금 버전 그대로")
                notify(STATE["msg"])
                return
        for item in src.iterdir():
            if item.name in KEEP:
                continue
            dst = ROOT / item.name
            if dst.is_dir():
                shutil.rmtree(dst)
            (shutil.copytree if item.is_dir() else shutil.copy2)(item, dst)
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")], timeout=300)
        (ROOT / ".version").write_text(sha)
        STATE.update(msg=f"✅ {sha} 로 바꿨어요. 다시 켜는 중…")
        notify(f"🆕 코인봇을 새 버전({sha})으로 업데이트했어요")
        time.sleep(2)
        os._exit(0)                     # systemd(Restart=always)가 새 코드로 다시 켬
    except Exception as e:
        STATE.update(running=False, msg=f"업데이트 실패: {type(e).__name__}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def start(notify, force=False) -> dict:
    if STATE["running"]:
        return dict(ok=False, msg=STATE["msg"])
    sha = latest()
    if not sha:
        return dict(ok=False, msg="GitHub 에 연결하지 못했어요")
    if sha == version() and not force:
        return dict(ok=True, msg=f"이미 최신이에요 ({sha})")
    threading.Thread(target=_apply, args=(sha, notify), daemon=True).start()
    return dict(ok=True, msg=f"{sha} 로 업데이트 시작… 1~2분 뒤 화면이 새로 고쳐져요")

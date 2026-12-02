"""코인봇 공통 설정·경로. 주식 로봇(tossbot)과 완전히 따로 — 폴더·설정·키·기록·화면 전부 별개."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # coinbot/
REPO = "ehdqls5892-netizen/stock-chart"
PORT = int(os.getenv("COIN_PORT", "8788"))
VERSION_FILE = ROOT / ".version"


def data_dir() -> Path:
    d = Path(os.getenv("COIN_DATA", str(ROOT / "data")))
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_env():
    f = ROOT / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def cfg() -> dict:
    try:
        return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def version() -> str:
    try:
        return VERSION_FILE.read_text().strip()
    except Exception:
        return "dev"

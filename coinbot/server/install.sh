#!/usr/bin/env bash
# 코인봇 설치 (주식 로봇과 별개 프로그램). 서버에서 한 줄:
#   curl -fsSL https://raw.githubusercontent.com/ehdqls5892-netizen/stock-chart/main/coinbot/server/install.sh | bash
set -e
REPO="ehdqls5892-netizen/stock-chart"
DIR="$HOME/coinbot"
echo "== 1/4 코인봇 내려받기 → $DIR"
T=$(mktemp -d)
curl -fsSL "https://codeload.github.com/$REPO/tar.gz/refs/heads/main" | tar xz -C "$T"
mkdir -p "$DIR"
cp -r "$T"/*/coinbot/. "$DIR"/
SHA=$(curl -fsSL "https://api.github.com/repos/$REPO/commits?path=coinbot&per_page=1" | python3 -c "import json,sys;print(json.load(sys.stdin)[0]['sha'][:7])" 2>/dev/null || echo dev)
echo "$SHA" > "$DIR/.version"
rm -rf "$T"
cd "$DIR"
sudo apt-get install -y -qq python3-venv >/dev/null 2>&1 || true
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt

echo "== 2/4 키 (.env)"
if [ ! -f .env ]; then
  cp .env.example .env
  # 주식 로봇이 같은 서버에 있으면: 텔레그램 알림만 같은 봇으로 '보내기만' (명령은 코인봇 앱에서)
  for E in "$HOME/tossbot/.env" "$HOME/stock-chart/tossbot/.env" /root/tossbot/.env; do
    if [ -f "$E" ] && grep -q '^TG_TOKEN=.\+' "$E"; then
      sed -i "s#^COIN_TG_TOKEN=.*#COIN_TG_TOKEN=$(grep '^TG_TOKEN=' "$E" | cut -d= -f2-)#; s#^COIN_TG_CHAT=.*#COIN_TG_CHAT=$(grep '^TG_CHAT=' "$E" | cut -d= -f2-)#; s#^COIN_TG_SHARED=.*#COIN_TG_SHARED=1#" .env
      grep -q '^ANTHROPIC_API_KEY=.\+' "$E" && sed -i "s#^ANTHROPIC_API_KEY=.*#ANTHROPIC_API_KEY=$(grep '^ANTHROPIC_API_KEY=' "$E" | cut -d= -f2-)#" .env
      echo "   주식 로봇 텔레그램으로 알림만 보내게 맞췄어요 (전용 봇을 원하면: cb 키)"
      break
    fi
  done
  chmod 600 .env
fi

echo "== 3/4 자동 실행 등록 (coinbot 서비스, 주식 로봇 tossbot 과 따로)"
sudo tee /etc/systemd/system/coinbot.service >/dev/null <<UNIT
[Unit]
Description=Coin bot (paper)
After=network-online.target
Wants=network-online.target

[Service]
User=$(whoami)
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python -m engine.main
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now coinbot
chmod +x server/cb; sudo ln -sf "$DIR/server/cb" /usr/local/bin/cb

echo "== 4/4 휴대폰 앱 주소"
"$DIR/server/cb" 앱 || true
echo
echo "✅ 코인봇 설치 끝. 서버 명령: cb 상태 | cb 기록 | cb 앱 | cb 키 | cb 재시작 | cb 업데이트"

#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
. .venv/bin/activate
set -a; . ./.env; set +a
mkdir -p logs
(uvicorn web.app:app --host "${WEB_HOST:-127.0.0.1}" --port "${WEB_PORT:-8000}" >>logs/web.log 2>&1) &
WEB_PID=$!
sleep 2
echo "Starting temporary Cloudflare Quick Tunnel..."
cloudflared tunnel --url "http://${WEB_HOST:-127.0.0.1}:${WEB_PORT:-8000}" --no-autoupdate 2>&1 | tee logs/cloudflared.log &
CF_PID=$!
sleep 8
URL=$(grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' logs/cloudflared.log | head -n1 || true)
if [ -n "$URL" ]; then
  sed -i "s#^WEB_URL=.*#WEB_URL=$URL#" .env
  export WEB_URL="$URL"
  echo "Web terminal URL: $URL"
else
  echo "Cloudflare URL not detected yet. Check logs/cloudflared.log"
fi
python bot.py

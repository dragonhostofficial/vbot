#!/usr/bin/env bash
set -e
if [ "$EUID" -ne 0 ]; then echo "Run as root: sudo ./install.sh"; exit 1; fi
apt-get update
apt-get install -y python3 python3-venv python3-pip lxd-client cloudflared
if ! command -v lxc >/dev/null 2>&1; then echo "LXD CLI not found. Install/configure LXD first."; exit 1; fi
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
if [ ! -f .env ]; then cp .env.example .env; fi
python3 - <<'PY'
from pathlib import Path
import secrets
p=Path(".env")
s=p.read_text()
s=s.replace("replace_with_a_random_64_character_secret", secrets.token_hex(32))
p.write_text(s)
PY
read -rp "Discord Bot Token: " TOKEN
read -rp "Admin Discord User ID: " ADMIN
read -rp "Command Prefix [!]: " PREFIX
PREFIX=${PREFIX:-!}
python3 - "$TOKEN" "$ADMIN" "$PREFIX" <<'PY'
from pathlib import Path
import sys
p=Path(".env")
s=p.read_text()
for k,v in zip(("BOT_TOKEN","ADMIN_ID","PREFIX"),sys.argv[1:]):
    import re
    s=re.sub(rf"(?m)^{k}=.*$", f"{k}={v}", s)
p.write_text(s)
PY
chmod +x start.sh
echo "Install complete. Edit WEB_URL in .env after Cloudflare Tunnel starts, then restart."

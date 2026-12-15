# Dragon VPS Deploy Bot

Discord bot + browser terminal for deploying **unprivileged Ubuntu 24.04 LXD containers** on the host.

## Features
- Admin-only `!vps create RAM CPU DISK @user`
- Sequential VPS IDs and random per-VPS passwords
- Credentials delivered by Discord DM
- Browser terminal using xterm.js and SSH into the assigned container
- Cloudflare Quick Tunnel (temporary `trycloudflare.com` URL)
- Admin commands: `!vps-list`, `!vps-start ID`, `!vps-stop ID`, `!vps-delete ID`
- `!vps-info ID` for owner/admin

## Requirements / important
- Ubuntu 24.04 host with LXD installed and already initialized.
- LXD storage pool name must match `LXD_STORAGE_POOL` in `.env`.
- The host must have a working LXD bridge and container IPv4 connectivity.
- Run the bot as a host account that has permission to use LXD.
- The terminal is a privileged shell **inside that VPS container**, not the host.
- This starter uses a Cloudflare Quick Tunnel: its URL can change after restart. For a permanent domain, configure a named Cloudflare Tunnel and set `WEB_URL` to your domain.
- Never expose port 8000 directly to the public internet. Keep it bound to 127.0.0.1 and use the tunnel.
- Password-based SSH is enabled inside each container for this prototype. Use a strong password and restrict access to the Cloudflare URL.

## Install
```bash
unzip dragon_vps_deploy_bot.zip
cd dragon_vps_deploy_bot
chmod +x install.sh start.sh
sudo ./install.sh
```
Installer asks for Discord bot token, admin Discord user ID, and prefix.

Edit `.env` if your LXD pool is not `default`, then start:
```bash
sudo ./start.sh
```
The script prints the Cloudflare URL. If the bot starts before the tunnel URL is ready, update `WEB_URL` in `.env` and restart.

## Discord usage
```text
!vps create 4 2 20 @user
!vps-list
!vps-info 1
!vps-stop 1
!vps-start 1
!vps-delete 1
!help
```

## Discord Developer Portal
Enable **Message Content Intent** for the bot. Invite it with bot + send messages + read message history + use application commands permissions as appropriate.

## Production hardening before public use
- Use a named Cloudflare Tunnel with Access policies and a stable hostname.
- Add per-user quotas, audit logs, rate limits, backup/restore, and automated expiry.
- Replace the prototype's password-based SSH flow with short-lived SSH certificates or a dedicated terminal gateway.
- Add CSRF protection and stronger session handling; do not share credentials in public channels.
- Review LXD host security and resource quotas before allowing untrusted users.

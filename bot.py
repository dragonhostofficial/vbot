import os, re, secrets, string, subprocess, asyncio, sqlite3, logging
from datetime import datetime, timezone
import discord
from discord.ext import commands
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
PREFIX = os.getenv("PREFIX", "!")
DB = os.getenv("DB_PATH", "dragon_vps.db")
IMAGE = os.getenv("LXD_IMAGE", "ubuntu:24.04")
POOL = os.getenv("LXD_STORAGE_POOL", "default")
WEB_URL = os.getenv("WEB_URL", "https://YOUR-CLOUDFLARE-URL")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("dragon-vps")

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix=lambda b, m: get_prefix(), intents=intents, help_command=None)

def get_prefix():
    return os.getenv("PREFIX", "!")

def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS vps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL, container TEXT UNIQUE NOT NULL,
            ram INTEGER NOT NULL, cpu INTEGER NOT NULL, disk INTEGER NOT NULL,
            password_hash TEXT NOT NULL, created_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'running'
        )""")

def run_lxc(*args, timeout=900):
    return subprocess.run(["lxc", *args], text=True, capture_output=True, timeout=timeout, check=True)

def make_password(n=20):
    alphabet = string.ascii_letters + string.digits + "!@#$%_-"
    return "".join(secrets.choice(alphabet) for _ in range(n))

def safe_container(vps_id):
    return f"dragon-vps-{vps_id}"


def create_container(vps_id, ram, cpu, disk, password):
    name = safe_container(vps_id)
    # cloud-init requires a crypt(3) password hash, not the plaintext login password.
    hash_proc = subprocess.run(["openssl", "passwd", "-6", "-stdin"], input=password,
                               text=True, capture_output=True, check=True)
    password_hash = hash_proc.stdout.strip()
    cloud_init = f"""#cloud-config
package_update: true
packages:
  - openssh-server
users:
  - default
  - name: dragon
    groups: [sudo]
    shell: /bin/bash
    sudo: ALL=(ALL) NOPASSWD:ALL
    lock_passwd: false
    passwd: '{password_hash}'
ssh_pwauth: true
"""
    # Initialize first, apply cloud-init and limits, then start so cloud-init sees them on first boot.
    run_lxc("init", IMAGE, name, "-s", POOL, "-c", f"user.user-data={cloud_init}", timeout=900)
    try:
        run_lxc("config", "set", name, "limits.memory", f"{ram}GiB")
        run_lxc("config", "set", name, "limits.cpu", str(cpu))
        run_lxc("config", "device", "override", name, "root", f"size={disk}GiB")
        run_lxc("start", name, timeout=180)
        for _ in range(120):
            p = subprocess.run(["lxc", "exec", name, "--", "bash", "-lc",
                                "id dragon >/dev/null 2>&1 && systemctl is-active --quiet ssh"],
                               capture_output=True, text=True)
            if p.returncode == 0:
                break
            import time; time.sleep(4)
        else:
            raise RuntimeError("Cloud-init/SSH did not become ready in time.")
        import json
        info = json.loads(run_lxc("list", name, "--format", "json").stdout)[0]
        addresses = info.get("state", {}).get("network", {})
        ips = [a["address"] for nic in addresses.values() for a in nic.get("addresses", [])
               if a.get("family") == "inet" and not a["address"].startswith("127.")]
        if not ips:
            raise RuntimeError("Container has no IPv4 address; check the LXD bridge.")
        return name, ips[0]
    except Exception:
        subprocess.run(["lxc", "delete", name, "--force"], capture_output=True)
        raise

def admin_only():
    async def predicate(ctx):
        if ctx.author.id != ADMIN_ID:
            await ctx.reply("You are not authorized to use this command.", mention_author=False)
            return False
        return True
    return commands.check(predicate)

@bot.event
async def on_ready():
    init_db()
    log.info("DRAGON VPS BOT online as %s", bot.user)

@bot.command(name="help")
async def help_cmd(ctx):
    await ctx.reply(
        f"**Dragon VPS Manager**\n"
        f"`{get_prefix()}vps create <ram_GB> <cpu> <disk_GB> @user` — deploy VPS (admin)\n"
        f"`{get_prefix()}vps-list` — list VPS (admin)\n"
        f"`{get_prefix()}vps-stop <id>` / `{get_prefix()}vps-start <id>` / `{get_prefix()}vps-delete <id>` — manage VPS (admin)\n"
        f"`{get_prefix()}vps-info <id>` — view your VPS details",
        mention_author=False
    )

@bot.group(name="vps", invoke_without_command=True)
async def vps_group(ctx):
    await ctx.send(f"Usage: `{get_prefix()}vps create <ram_GB> <cpu> <disk_GB> @user`")

@vps_group.command(name="create")
@admin_only()
async def vps_create(ctx, ram: int, cpu: int, disk: int, member: discord.Member):
    if not (1 <= ram <= 32 and 1 <= cpu <= 16 and 5 <= disk <= 500):
        return await ctx.reply("Limits: RAM 1–32 GB, CPU 1–16, disk 5–500 GB.")
    await ctx.reply(f"Creating an Ubuntu 24.04 VPS for {member.mention}. This may take a few minutes.")
    password = make_password()
    with db() as c:
        cur = c.execute(
            "INSERT INTO vps(owner_id,container,ram,cpu,disk,password_hash,created_at) VALUES(?,?,?,?,?,?,?)",
            (member.id, "pending-" + secrets.token_hex(6), ram, cpu, disk,
             generate_password_hash(password), datetime.now(timezone.utc).isoformat())
        )
        vps_id = cur.lastrowid
    container = safe_container(vps_id)
    try:
        # Replace temporary unique container name with final container name.
        name, ip = await asyncio.to_thread(create_container, vps_id, ram, cpu, disk, password)
        with db() as c:
            c.execute("UPDATE vps SET container=? WHERE id=?", (name, vps_id))
        url = WEB_URL.rstrip("/")
        dm = (f"**Your VPS is ready!**\nVPS ID: `{vps_id}`\n"
              f"VPS Password: `{password}`\nRAM: {ram} GB | CPU: {cpu} | Disk: {disk} GB\n"
              f"Web Terminal: {url}\n\nOpen the terminal link and enter your VPS ID and password.\n"
              "Keep this password private. The terminal is scoped to this VPS.")
        try:
            await member.send(dm)
            await ctx.send(f"VPS `{vps_id}` deployed. Login details sent to {member.mention}.")
        except discord.Forbidden:
            await ctx.send(f"VPS `{vps_id}` deployed, but I could not DM {member.mention}. Ask them to enable DMs.")
    except Exception as e:
        log.exception("VPS deployment failed")
        with db() as c:
            c.execute("DELETE FROM vps WHERE id=?", (vps_id,))
        await ctx.send(f"Deployment failed: `{str(e)[:500]}`")

@bot.command(name="vps-list")
@admin_only()
async def vps_list(ctx):
    with db() as c:
        rows = c.execute("SELECT id,owner_id,ram,cpu,disk,status FROM vps ORDER BY id").fetchall()
    if not rows: return await ctx.send("No VPS instances.")
    lines = [f"`#{r['id']}` <@{r['owner_id']}> · {r['ram']}GB RAM · {r['cpu']} CPU · {r['disk']}GB · {r['status']}" for r in rows]
    await ctx.send("**VPS List**\n" + "\n".join(lines))

@bot.command(name="vps-info")
async def vps_info(ctx, vps_id: int):
    with db() as c:
        r = c.execute("SELECT * FROM vps WHERE id=?", (vps_id,)).fetchone()
    if not r or (ctx.author.id != ADMIN_ID and ctx.author.id != r["owner_id"]):
        return await ctx.reply("VPS not found or access denied.")
    await ctx.reply(f"VPS `#{vps_id}` · {r['ram']}GB RAM · {r['cpu']} CPU · {r['disk']}GB disk · {r['status']}")

async def admin_lxc(ctx, action, vps_id):
    with db() as c:
        r = c.execute("SELECT * FROM vps WHERE id=?", (vps_id,)).fetchone()
    if not r: return await ctx.reply("VPS ID not found.")
    try:
        await asyncio.to_thread(run_lxc, action, r["container"], timeout=180)
        with db() as c:
            c.execute("UPDATE vps SET status=? WHERE id=?", ("running" if action=="start" else "stopped", vps_id))
        await ctx.reply(f"VPS `{vps_id}` {action} completed.")
    except Exception as e: await ctx.reply(f"Operation failed: `{str(e)[:300]}`")

@bot.command(name="vps-stop")
@admin_only()
async def vps_stop(ctx, vps_id: int): await admin_lxc(ctx, "stop", vps_id)

@bot.command(name="vps-start")
@admin_only()
async def vps_start(ctx, vps_id: int): await admin_lxc(ctx, "start", vps_id)

@bot.command(name="vps-delete")
@admin_only()
async def vps_delete(ctx, vps_id: int):
    with db() as c:
        r = c.execute("SELECT * FROM vps WHERE id=?", (vps_id,)).fetchone()
    if not r: return await ctx.reply("VPS ID not found.")
    try:
        await asyncio.to_thread(run_lxc, "delete", r["container"], "--force", timeout=180)
        with db() as c: c.execute("DELETE FROM vps WHERE id=?", (vps_id,))
        await ctx.reply(f"VPS `{vps_id}` deleted.")
    except Exception as e: await ctx.reply(f"Delete failed: `{str(e)[:300]}`")

if not TOKEN:
    raise SystemExit("BOT_TOKEN missing. Run ./install.sh first.")
init_db()
bot.run(TOKEN)

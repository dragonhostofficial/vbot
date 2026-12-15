import os, sqlite3, asyncio, json, logging
from pathlib import Path
from fastapi import FastAPI, Request, Form, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from werkzeug.security import check_password_hash
import asyncssh

DB = os.getenv("DB_PATH", "dragon_vps.db")
app = FastAPI(title="Dragon VPS Web Terminal")
logging.basicConfig(level=logging.INFO)

def get_vps(vps_id):
    with sqlite3.connect(DB) as c:
        c.row_factory = sqlite3.Row
        return c.execute("SELECT * FROM vps WHERE id=?", (vps_id,)).fetchone()

@app.get("/", response_class=HTMLResponse)
async def home():
    return (Path(__file__).parent / "index.html").read_text()

@app.post("/login")
async def login(vps_id: int = Form(...), password: str = Form(...)):
    row = get_vps(vps_id)
    if not row or row["status"] != "running" or not check_password_hash(row["password_hash"], password):
        return HTMLResponse("Invalid VPS ID/password or VPS is stopped. <a href='/'>Try again</a>", status_code=401)
    # Short-lived signed token is intentionally not persisted; websocket revalidates credentials.
    from itsdangerous import URLSafeTimedSerializer
    secret = os.getenv("SESSION_SECRET")
    token = URLSafeTimedSerializer(secret, salt="dragon-terminal").dumps({"id": vps_id, "pw": password})
    return RedirectResponse(url=f"/terminal?token={token}", status_code=303)

@app.get("/terminal", response_class=HTMLResponse)
async def terminal():
    return (Path(__file__).parent / "terminal.html").read_text()

@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    try:
        token = websocket.query_params.get("token", "")
        from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
        serializer = URLSafeTimedSerializer(os.getenv("SESSION_SECRET"), salt="dragon-terminal")
        try:
            data = serializer.loads(token, max_age=300)
        except (BadSignature, SignatureExpired):
            await websocket.close(code=1008); return
        row = get_vps(int(data["id"]))
        if not row or row["status"] != "running" or not check_password_hash(row["password_hash"], data["pw"]):
            await websocket.close(code=1008); return
        # Resolve the container's current private IPv4 address from LXD.
        proc = await asyncio.create_subprocess_exec("lxc", "list", row["container"], "--format", "json",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, _ = await proc.communicate()
        info = json.loads(out.decode())[0]
        addresses = info.get("state", {}).get("network", {})
        ips = [a["address"] for nic in addresses.values() for a in nic.get("addresses", [])
               if a.get("family") == "inet" and not a["address"].startswith("127.")]
        if not ips:
            await websocket.send_text("\r\nVPS has no reachable IPv4 address.\r\n")
            await websocket.close(); return
        async with asyncssh.connect(ips[0], username="dragon", password=data["pw"],
                                    known_hosts=None, connect_timeout=15) as conn:
            process = await conn.create_process(term_type="xterm-256color", encoding=None)
            async def to_browser():
                while True:
                    chunk = await process.stdout.read(4096)
                    if not chunk: break
                    await websocket.send_bytes(chunk)
            async def from_browser():
                while True:
                    msg = await websocket.receive()
                    if msg.get("type") == "websocket.disconnect": break
                    if msg.get("bytes") is not None: process.stdin.write(msg["bytes"])
                    elif msg.get("text") is not None:
                        try:
                            event = json.loads(msg["text"])
                            if event.get("type") == "resize":
                                process.change_terminal_size(int(event["cols"]), int(event["rows"]))
                            elif event.get("type") == "input":
                                process.stdin.write(event.get("data", "").encode())
                        except Exception: pass
            await asyncio.gather(to_browser(), from_browser())
    except WebSocketDisconnect:
        pass
    except Exception:
        logging.exception("Terminal session error")
        try: await websocket.close(code=1011)
        except Exception: pass

"""Windows host: ddagrab -> h264_qsv -> Annex B access units -> WebSocket, plus input injection."""
import argparse, asyncio, ctypes, json, ssl
from pathlib import Path
from aiohttp import web, WSMsgType

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # physical pixels
except Exception:
    pass
user32 = ctypes.windll.user32
LEFTDOWN, LEFTUP, WHEEL = 0x0002, 0x0004, 0x0800
WEB = Path(__file__).parent / "web"


def ffmpeg_cmd(a):
    src = f"ddagrab=output_idx={a.output}:framerate={a.fps}:draw_mouse=1"
    bsf = "dump_extra=freq=keyframe,h264_metadata=aud=insert"
    if a.sw:  # CPU fallback
        return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-init_hw_device", "d3d11va",
                "-filter_complex", f"{src},hwdownload,format=bgra,format=yuv420p",
                "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                "-b:v", f"{a.bitrate}M", "-g", str(a.fps // 2), "-bf", "0",
                "-bsf:v", bsf, "-f", "h264", "pipe:1"]
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-init_hw_device", "d3d11va",
            "-filter_complex", f"{src},hwmap=derive_device=qsv,format=qsv",
            "-c:v", "h264_qsv", "-profile:v", "high", "-b:v", f"{a.bitrate}M",
            "-maxrate", f"{a.bitrate}M", "-g", str(a.fps // 2), "-bf", "0",
            "-look_ahead", "0", "-async_depth", "1",
            "-bsf:v", bsf, "-f", "h264", "pipe:1"]


def nal_units(au):
    """Yield (offset_of_start_code, nal_type)."""
    i = au.find(b"\x00\x00\x01")
    while i >= 0 and i + 3 < len(au):
        yield i, au[i + 3] & 0x1F
        i = au.find(b"\x00\x00\x01", i + 3)


class Client:
    def __init__(self, ws):
        self.ws, self.q, self.wait_key = ws, asyncio.Queue(maxsize=3), True


class Hub:
    def __init__(self, a):
        self.a, self.clients, self.config = a, set(), None

    def publish(self, au):
        key = False
        for off, t in nal_units(au):
            if t == 5:
                key = True
            elif t == 7 and self.config is None:
                p, c, l = au[off + 4], au[off + 5], au[off + 6]
                self.config = {"t": "config", "codec": f"avc1.{p:02x}{c:02x}{l:02x}",
                               "w": self.a.width, "h": self.a.height}
        msg = (b"\x01" if key else b"\x00") + au
        for c in self.clients:
            if c.wait_key and not key:
                continue
            try:
                c.q.put_nowait(msg)
                if key:
                    c.wait_key = False
            except asyncio.QueueFull:  # client behind: drop backlog, resync on next IDR
                while not c.q.empty():
                    c.q.get_nowait()
                if key:
                    c.q.put_nowait(msg)
                    c.wait_key = False
                else:
                    c.wait_key = True


async def pump(hub):
    proc = await asyncio.create_subprocess_exec(*ffmpeg_cmd(hub.a), stdout=asyncio.subprocess.PIPE)
    buf, scan, started = bytearray(), 0, False
    while True:
        chunk = await proc.stdout.read(1 << 16)
        if not chunk:
            print("ffmpeg exited; check the command/output index (try --sw)")
            return
        buf += chunk
        while True:
            i = buf.find(b"\x00\x00\x01", scan)
            if i < 0 or i + 3 >= len(buf):
                scan = max(0, len(buf) - 3)
                break
            if buf[i + 3] & 0x1F == 9:  # access unit delimiter
                if started and i > 0:
                    hub.publish(bytes(buf[:i]))
                del buf[:i]
                started, scan = True, 3
            else:
                scan = i + 3


def inject(a, m):
    t = m.get("t")
    if t in ("down", "move", "up"):
        x = a.mon_x + int(min(max(m["x"], 0), 1) * (a.width - 1))
        y = a.mon_y + int(min(max(m["y"], 0), 1) * (a.height - 1))
        user32.SetCursorPos(x, y)
        if t == "down":
            user32.mouse_event(LEFTDOWN, 0, 0, 0, 0)
        elif t == "up":
            user32.mouse_event(LEFTUP, 0, 0, 0, 0)
    elif t == "scroll":
        user32.mouse_event(WHEEL, 0, 0, int(m["dy"]) & 0xFFFFFFFF, 0)


async def ws_handler(request):
    hub, a = request.app["hub"], request.app["args"]
    ws = web.WebSocketResponse(heartbeat=10, max_msg_size=4096)
    await ws.prepare(request)
    c = Client(ws)
    if hub.config:
        await ws.send_str(json.dumps(hub.config))
    hub.clients.add(c)

    async def sender():
        while True:
            await ws.send_bytes(await c.q.get())

    task = asyncio.create_task(sender())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    inject(a, json.loads(msg.data))
                except Exception as e:
                    print("input error:", e)
    finally:
        task.cancel()
        hub.clients.discard(c)
    return ws


async def on_start(app):
    app["pump"] = asyncio.create_task(pump(app["hub"]))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=int, default=1, help="DXGI output index of the virtual display")
    p.add_argument("--mon-x", type=int, default=0, help="virtual display left edge on the desktop")
    p.add_argument("--mon-y", type=int, default=0)
    p.add_argument("--width", type=int, default=2360)
    p.add_argument("--height", type=int, default=1640)
    p.add_argument("--fps", type=int, default=60)
    p.add_argument("--bitrate", type=int, default=25, help="Mbps")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--cert")
    p.add_argument("--key")
    p.add_argument("--sw", action="store_true", help="libx264 fallback")
    a = p.parse_args()

    app = web.Application()
    app["args"], app["hub"] = a, Hub(a)
    app.router.add_get("/", lambda r: web.FileResponse(WEB / "index.html"))
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/", WEB)
    app.on_startup.append(on_start)
    ctx = None
    if a.cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(a.cert, a.key)
    web.run_app(app, host=a.host, port=a.port, ssl_context=ctx)


if __name__ == "__main__":
    main()

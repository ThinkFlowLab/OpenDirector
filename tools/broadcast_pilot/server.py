"""Local broadcast pilot. Each process owns one show and one CPU puppet connection."""
import argparse
import asyncio
import hmac
import json
import logging
import secrets
import time
from pathlib import Path

from aiohttp import ClientSession, WSMsgType, web

HERE = Path(__file__).parent
LOG = logging.getLogger(__name__)
MAX_CHUNK_BYTES = 12 * 1024 * 1024


class Broadcast:
    def __init__(self, upstream, rundown):
        self.upstream = upstream
        self.rundown = rundown
        self.position = 0
        self.status = "connecting"
        self.host = None
        self.socket = None
        self.current = None
        self.can_advance = False
        self.waiting_for_stop = False
        self.latest_request = -1
        self.retired_through = -1
        self.listeners = set()
        self.pending = asyncio.Queue(maxsize=12)
        self.cut = asyncio.Event()
        self.commands = asyncio.Lock()

    def notify(self):
        for changed in self.listeners:
            changed.set()

    def clear_media(self):
        self.current = None
        self.cut.set()
        self.cut = asyncio.Event()
        while not self.pending.empty():
            self.pending.get_nowait()
        self.notify()

    async def cue(self):
        await self.socket.send_json({"type": "text", "text": self.rundown[self.position]})

    async def command(self, name, expected_position):
        async with self.commands:
            if self.status != "live" or expected_position != self.position:
                return
            if name == "end":
                self.status = "ended"
                self.clear_media()
                await self.socket.close()
            elif name == "next" and self.can_advance and self.position + 1 < len(self.rundown):
                self.can_advance = False
                self.waiting_for_stop = True
                self.position += 1
                self.clear_media()
                await self.cue()

    async def run(self):
        try:
            async with ClientSession() as client, client.ws_connect(self.upstream, heartbeat=20) as ws:
                self.socket = ws
                await ws.send_json({"type": "hello", "mode": "public", "video_codecs": ["jpeg"]})
                player = asyncio.create_task(self.play(ws))
                reader = asyncio.create_task(self.read(ws))
                try:
                    done, _ = await asyncio.wait((reader, player), return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                finally:
                    for task in (reader, player):
                        task.cancel()
                    await asyncio.gather(reader, player, return_exceptions=True)
        except Exception:
            LOG.exception("CPU puppet connection ended")
        finally:
            self.socket = None
            if self.status != "ended":
                self.status = "offline"
            self.clear_media()

    async def read(self, ws):
        header = None
        parts = []
        size = 0
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                event = json.loads(msg.data)
                kind = event.get("type")
                if kind == "status" and self.host is None:
                    self.host = event["session"]
                    self.status = "live"
                    self.notify()
                    await self.cue()
                elif kind == "stop":
                    header = None
                    parts = []
                    self.retired_through = self.latest_request
                    self.waiting_for_stop = False
                    self.clear_media()
                elif kind == "error":
                    raise RuntimeError("Puppet reported a session error")
                elif kind == "chunk":
                    request = event["request"]
                    self.latest_request = max(self.latest_request, request)
                    header = None
                    parts = []
                    if self.waiting_for_stop or request <= self.retired_through:
                        continue
                    if (event.get("codec") != "jpeg" or not 0 < event["n_frames"] <= 120
                            or not 0 < event["duration"] <= 10 or not 0 < event["fps"] <= 120
                            or not 8000 <= event["sample_rate"] <= 192000):
                        raise ValueError("Unsupported puppet chunk")
                    header = {key: event[key] for key in
                              ("request", "chunk", "n_frames", "fps", "sample_rate", "duration")}
                    size = 0
            elif msg.type == WSMsgType.BINARY and header is not None:
                size += len(msg.data)
                if size > MAX_CHUNK_BYTES:
                    raise ValueError("Puppet chunk too large")
                parts.append(msg.data)
                if len(parts) == header["n_frames"] + 1:
                    if not self.waiting_for_stop:
                        self.pending.put_nowait((header, parts))
                    header = None
                    parts = []

    async def play(self, ws):
        while True:
            header, parts = await self.pending.get()
            cut = self.cut
            started = time.monotonic()
            self.current = (header, parts, started)
            self.can_advance = True
            self.notify()
            key = {k: header[k] for k in ("request", "chunk")}
            await ws.send_json({"type": "chunk_start", **key})
            try:
                await asyncio.wait_for(cut.wait(), max(0, started + header["duration"] - time.monotonic()))
            except asyncio.TimeoutError:
                if cut.is_set():
                    continue
                await ws.send_json({"type": "chunk_end", **key, "painted": []})
                self.current = None
                self.notify()

    async def publish(self, ws, changed):
        previous = None
        while True:
            await changed.wait()
            changed.clear()
            current = self.current
            await ws.send_json({"type": "show", "status": self.status, "host": self.host,
                                "position": self.position, "count": len(self.rundown),
                                "segment": self.rundown[self.position], "has_media": current is not None,
                                "can_advance": self.can_advance})
            if current is not None and current is not previous:
                header, parts, started = current
                await ws.send_json({"type": "chunk", **header, "offset": time.monotonic() - started})
                async with asyncio.timeout(5):
                    for part in parts:
                        await ws.send_bytes(part)
            previous = current


def create_app(show, origin, producer_key):
    tickets = {}
    app = web.Application(client_max_size=4096)

    def same_origin(request):
        if request.headers.get("Origin") != origin or request.host != origin.split("://", 1)[1]:
            raise web.HTTPForbidden()

    async def page(request):
        filename = "client.js" if request.path == "/client.js" else "index.html"
        return web.FileResponse(HERE / filename, headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'unsafe-inline'; "
                                       "img-src blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        })

    async def issue(request):
        same_origin(request)
        role = request.match_info["role"]
        if role == "producer" and not hmac.compare_digest(
                request.headers.get("Authorization", "").encode(), f"Bearer {producer_key}".encode()):
            raise web.HTTPForbidden()
        now = time.monotonic()
        for token in [token for token, (_, expiry) in tickets.items() if expiry <= now]:
            del tickets[token]
        if len(tickets) >= 128:
            raise web.HTTPTooManyRequests()
        token = secrets.token_urlsafe(32)
        tickets[token] = (role, now + 30)
        return web.json_response({"ticket": token}, headers={"Cache-Control": "no-store"})

    async def socket(request):
        same_origin(request)
        ws = web.WebSocketResponse(max_msg_size=2048, heartbeat=20)
        await ws.prepare(request)
        try:
            first = await ws.receive(timeout=5)
        except asyncio.TimeoutError:
            await ws.close(code=1008)
            return ws
        entry = tickets.pop(first.data, None) if first.type == WSMsgType.TEXT else None
        if not entry or entry[1] <= time.monotonic():
            await ws.close(code=1008)
            return ws
        role = entry[0]
        changed = asyncio.Event()
        show.listeners.add(changed)
        changed.set()

        async def receive():
            async for msg in ws:
                if role != "producer" or msg.type != WSMsgType.TEXT:
                    await ws.close(code=1008)
                    return
                try:
                    command = json.loads(msg.data)
                    await show.command(command["type"], command["position"])
                except (ValueError, KeyError, TypeError):
                    await ws.close(code=1008)
                    return

        tasks = [asyncio.create_task(receive()), asyncio.create_task(show.publish(ws, changed))]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (ConnectionResetError, TimeoutError):
            pass
        finally:
            show.listeners.discard(changed)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        return ws

    async def lifetime(_):
        task = asyncio.create_task(show.run())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app.cleanup_ctx.append(lifetime)
    for path in ("/producer", "/viewer", "/client.js"):
        app.router.add_get(path, page)
    app.router.add_post("/tickets/{role:producer|viewer}", issue)
    app.router.add_get("/ws", socket)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8210)
    parser.add_argument("--puppet-port", type=int, default=8201)
    parser.add_argument("--segment", action="append", help="Puppet cue for one rundown segment, in order")
    args = parser.parse_args()
    origin = f"http://127.0.0.1:{args.port}"
    key = secrets.token_urlsafe(32)
    rundown = args.segment or ["Open the book discussion", "Introduce the first reading", "Close the show"]
    print(f"Producer: {origin}/producer#{key}\nViewer: {origin}/viewer", flush=True)
    web.run_app(create_app(Broadcast(f"ws://127.0.0.1:{args.puppet_port}/ws", rundown), origin, key),
                host="127.0.0.1", port=args.port, access_log=None)

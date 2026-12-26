import asyncio
import unittest
import time
from unittest.mock import patch

from aiohttp import WSServerHandshakeError, WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer, unused_port

from server import Broadcast, create_app


class PilotTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.connections = 0
        self.cues = []
        self.ready = asyncio.Event()
        self.closed = asyncio.Event()

        async def puppet(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            self.connections += 1
            self.assertEqual(await ws.receive_json(), {"type": "hello", "mode": "public", "video_codecs": ["jpeg"]})
            self.puppet = ws
            await ws.send_json({"type": "status", "session": "test-host"})
            try:
                async for msg in ws:
                    data = msg.json()
                    if data["type"] == "text":
                        self.cues.append(data["text"])
                        self.ready.set()
            finally:
                self.closed.set()
            return ws

        upstream = web.Application()
        upstream.router.add_get("/ws", puppet)
        server = TestServer(upstream)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        port = unused_port()
        self.origin = f"http://127.0.0.1:{port}"
        self.show = Broadcast(str(server.make_url("/ws")).replace("http:", "ws:"), ["Opening", "Reading"])
        self.client = TestClient(TestServer(create_app(self.show, self.origin, "test-key"), port=port))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        await asyncio.wait_for(self.ready.wait(), 2)

    async def ticket(self, role="viewer"):
        headers = {"Origin": self.origin}
        if role == "producer":
            headers["Authorization"] = "Bearer test-key"
        result = await self.client.post("/tickets/" + role, headers=headers)
        self.assertEqual(result.status, 200)
        return (await result.json())["ticket"]

    async def attach(self, ticket):
        ws = await self.client.ws_connect("/ws", origin=self.origin)
        await ws.send_str(ticket)
        return ws

    async def test_origin_and_single_use(self):
        for origin in ("http://example.invalid", self.origin + ".invalid", "null", ""):
            result = await self.client.post("/tickets/viewer", headers={"Origin": origin})
            self.assertEqual(result.status, 403)
            with self.assertRaises(WSServerHandshakeError):
                await self.client.ws_connect("/ws", origin=origin)
        result = await self.client.post("/tickets/producer", headers={"Origin": self.origin})
        self.assertEqual(result.status, 403)
        token = await self.ticket()
        a, b = await asyncio.gather(self.attach(token), self.attach(token))
        replies = await asyncio.gather(a.receive(), b.receive())
        self.assertCountEqual([m.type for m in replies], [WSMsgType.TEXT, WSMsgType.CLOSE])
        self.assertEqual(next(m.data for m in replies if m.type == WSMsgType.CLOSE), 1008)

    async def test_expired_ticket(self):
        with patch("server.time", wraps=time) as clock:
            clock.monotonic.return_value = 100
            ticket = await self.ticket()
            clock.monotonic.return_value = 130
            ws = await self.attach(ticket)
            self.assertEqual((await ws.receive()).data, 1008)

    async def test_viewer_cannot_direct_and_refresh_preserves_show(self):
        viewer = await self.attach(await self.ticket())
        self.assertEqual((await viewer.receive_json())["segment"], "Opening")
        await viewer.send_json({"type": "end", "position": 0})
        self.assertEqual((await viewer.receive()).data, 1008)
        producer = await self.attach(await self.ticket("producer"))
        await producer.receive_json()
        await producer.send_json({"type": "next", "position": 0})
        self.assertEqual((await producer.receive_json())["segment"], "Reading")
        await producer.close()
        viewer = await self.attach(await self.ticket())
        self.assertEqual((await viewer.receive_json())["position"], 1)
        producer = await self.attach(await self.ticket("producer"))
        self.assertEqual((await producer.receive_json())["host"], "test-host")
        self.assertEqual(self.connections, 1)
        self.assertEqual(self.cues, ["Opening", "Reading"])
        await producer.send_json({"type": "end", "position": 1})
        await asyncio.wait_for(self.closed.wait(), 2)
        self.assertEqual((await viewer.receive_json())["status"], "ended")

    async def test_late_join_starts_inside_same_chunk(self):
        first = await self.attach(await self.ticket())
        await first.receive_json()
        header = dict(type="chunk", request=3, chunk=1, n_frames=1, codec="jpeg",
                      sample_rate=16000, fps=1, duration=2)
        await self.puppet.send_json(header)
        await self.puppet.send_bytes(b"jpeg")
        await self.puppet.send_bytes(b"pcm")
        await first.receive_json()
        first_chunk = await first.receive_json()
        late = await self.attach(await self.ticket())
        await late.receive_json()
        late_chunk = await late.receive_json()
        self.assertGreater(late_chunk["offset"], first_chunk["offset"])
        self.assertEqual((late_chunk["request"], late_chunk["chunk"]), (3, 1))
        await first.close()
        self.assertEqual(await late.receive_bytes(), b"jpeg")
        self.assertEqual(await late.receive_bytes(), b"pcm")
        self.assertEqual(self.connections, 1)
        self.assertFalse(self.closed.is_set())

    async def test_host_loss_leaves_existing_and_new_viewers_offline(self):
        ws = await self.attach(await self.ticket())
        await ws.receive_json()
        await self.puppet.close()
        state = await asyncio.wait_for(ws.receive_json(), 2)
        self.assertEqual(state["status"], "offline")
        late = await self.attach(await self.ticket())
        self.assertEqual((await late.receive_json())["status"], "offline")
        self.assertEqual(self.connections, 1)

    async def test_partial_chunk_is_discarded_on_puppet_stop(self):
        ws = await self.attach(await self.ticket())
        await ws.receive_json()
        header = dict(type="chunk", request=1, chunk=0, n_frames=2, codec="jpeg",
                      sample_rate=16000, fps=2, duration=1)
        await self.puppet.send_json(header)
        await self.puppet.send_bytes(b"old")
        await self.puppet.send_json({"type": "stop"})
        await self.puppet.send_json(dict(header, request=2))
        for part in (b"first", b"second", b"pcm"):
            await self.puppet.send_bytes(part)
        async with asyncio.timeout(2):
            while (state := await ws.receive_json())["type"] != "chunk":
                self.assertEqual(state["type"], "show")
            self.assertEqual(state["request"], 2)
            self.assertEqual([await ws.receive_bytes() for _ in range(3)], [b"first", b"second", b"pcm"])


if __name__ == "__main__":
    unittest.main()

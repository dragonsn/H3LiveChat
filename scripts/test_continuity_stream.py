"""Regression coverage for reuse of a completed director stream, without API calls."""
import asyncio
import os
from pathlib import Path
import sys
from unittest import IsolatedAsyncioTestCase, main
from unittest.mock import Mock, patch
import httpx

sys.path.insert(0, os.getenv("H3_TEST_SRC", str(Path(__file__).resolve().parents[1]/"releases/latent-20261214-live")))
from app import conversation


class Reply(httpx.AsyncByteStream):
    def __init__(self, mode):
        self.mode = mode
        self.consumed = False
        self.closed = False

    async def __aiter__(self):
        yield b'data: {"choices":[{"delta":{"content":"{}"},"finish_reason":"stop"}]}\n\n'
        yield b'data: [DONE]\n\n'
        if self.mode == "stall":
            await asyncio.sleep(5)
        elif self.mode == "close":
            raise httpx.ReadError("peer closed")
        yield b'data: not another JSON object\n\n'
        self.consumed = True

    async def aclose(self):
        self.closed = True


class StreamTest(IsolatedAsyncioTestCase):
    async def complete(self, mode, host="https://api.deepseek.com/v1"):
        stream = Reply(mode)
        transport = httpx.MockTransport(lambda r: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=stream))
        async with httpx.AsyncClient(transport=transport) as client, asyncio.timeout(1):
            with patch.object(conversation.providers, "client", return_value=client):
                text, data = await conversation._call_once([], host, Mock())
        self.assertEqual(text, "{}")
        self.assertEqual(data["finish_reason"], "stop")
        self.assertTrue(stream.closed)
        return stream.consumed

    async def test_pool(self):
        self.assertTrue(await self.complete("normal"))

    async def test_keep_completed_reply_on_timeout(self):
        self.assertFalse(await self.complete("stall"))

    async def test_keep_completed_reply_on_close(self):
        self.assertFalse(await self.complete("close"))

    async def test_other_providers_unchanged(self):
        self.assertFalse(await self.complete("normal", "http://localhost/v1"))


if __name__ == "__main__":
    main()

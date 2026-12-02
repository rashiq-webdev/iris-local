"""A client that has already gone leaves no traceback in the server log (emulator test, 2026-12-01)."""
import inspect
import unittest
from unittest.mock import AsyncMock

from starlette.requests import Request
from starlette.websockets import WebSocketDisconnect

from jarvis_server import live_voice, screen


class DisconnectNoise(unittest.IsolatedAsyncioTestCase):
    async def test_a_cancelled_speech_request_is_answered_not_raised(self):
        scope = {"type": "http", "method": "POST", "path": "/", "query_string": b"", "headers": [],
                 "client": ("127.0.0.1", 1), "asgi": {"version": "3.0", "spec_version": "2.4"}}
        request = Request(scope, AsyncMock(return_value={"type": "http.disconnect"}))
        data, error = await live_voice._json(request, 16384)
        self.assertIsNone(data)
        self.assertEqual(error.status_code, 499)

    async def test_closing_a_socket_the_phone_already_left(self):
        for failure in (WebSocketDisconnect(code=1006), RuntimeError("already closed")):
            socket = AsyncMock()
            socket.close.side_effect = failure
            await screen._close_quietly(socket, 4000, "bye")  # no exception
            socket.close.assert_awaited_once_with(code=4000, reason="bye")

    async def test_other_errors_still_surface(self):
        socket = AsyncMock()
        socket.close.side_effect = ValueError("bug")
        with self.assertRaises(ValueError):
            await screen._close_quietly(socket, 4000, "bye")

    def test_the_video_handler_closes_quietly(self):
        self.assertIn("_close_quietly(websocket, code, reason)", inspect.getsource(screen.screen_video))


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
#
import importlib
import io
import logging
import unittest

import websocket
import websocket._logging as logging_module
from websocket._exceptions import WebSocketBadStatusException
from websocket._handshake import _get_resp_headers
from websocket._http import read_headers


class _Sock:
    def __init__(self, data):
        self.data = data

    def recv(self, size):
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


class LoggingHelperTests(unittest.TestCase):
    def setUp(self):
        # Reload to ensure a clean logger for each test
        self.logging_mod = importlib.reload(logging_module)
        self.logger = logging.getLogger("websocket")

    def tearDown(self):
        importlib.reload(logging_module)

    def test_enable_trace_toggles_handler_and_level(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        original_level = self.logger.level

        self.logging_mod.enableTrace(True, handler=handler)
        self.assertTrue(self.logging_mod.isEnabledForTrace())
        self.assertIn(handler, self.logger.handlers)
        self.assertEqual(self.logger.level, logging.DEBUG)

        self.logging_mod.enableTrace(False)
        self.assertFalse(self.logging_mod.isEnabledForTrace())
        self.assertNotIn(handler, self.logger.handlers)
        self.assertEqual(self.logger.level, original_level)

    def test_dump_and_trace_emit_only_when_enabled(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)

        self.logging_mod.enableTrace(True, handler=handler)
        self.logging_mod.dump("header", "payload")
        self.logging_mod.trace("trace-line")
        handler.flush()
        logged = stream.getvalue()
        self.assertIn("header", logged)
        self.assertIn("payload", logged)
        self.assertIn("trace-line", logged)

        stream.truncate(0)
        stream.seek(0)
        self.logging_mod.enableTrace(False)
        self.logging_mod.dump("hidden", "secret")
        self.logging_mod.trace("should-not-log")
        handler.flush()
        self.assertEqual(stream.getvalue(), "")


class WebSocketModuleTraceTests(unittest.TestCase):
    def tearDown(self):
        websocket.enableTrace(False)

    def test_public_enable_trace_controls_logging(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)

        websocket.enableTrace(True, handler=handler)
        websocket.dump("public", "message")
        websocket.trace("visible-trace")
        handler.flush()
        logged = stream.getvalue()
        self.assertIn("public", logged)
        self.assertIn("message", logged)
        self.assertIn("visible-trace", logged)

        stream.truncate(0)
        stream.seek(0)
        websocket.enableTrace(False)
        websocket.dump("hidden", "payload")
        websocket.trace("not-logged")
        handler.flush()
        self.assertEqual(stream.getvalue(), "")


class CredentialRedactionTests(unittest.TestCase):
    def tearDown(self):
        websocket.enableTrace(False)

    def _traced(self, fn):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        websocket.enableTrace(True, handler=handler)
        try:
            result = fn()
        finally:
            handler.flush()
            websocket.enableTrace(False)
        return result, stream.getvalue()

    def test_dump_redacts_credentials_and_query(self):
        _, logged = self._traced(
            lambda: websocket.dump(
                "request header",
                "GET /ws?token=query-secret HTTP/1.1\r\n"
                "Host: example.com\r\n"
                "Authorization: Bearer auth-secret\r\n"
                "Cookie: session=cookie-secret\r\n"
                "Proxy-Authorization: Basic proxy-secret\r\n\r\n",
            )
        )
        for secret in (
            "query-secret",
            "auth-secret",
            "cookie-secret",
            "proxy-secret",
        ):
            self.assertNotIn(secret, logged)
        self.assertIn("GET /ws?<redacted> HTTP/1.1", logged)
        self.assertIn("Host: example.com", logged)
        self.assertIn("Authorization: <redacted>", logged)

    def test_read_headers_trace_redacts_set_cookie(self):
        sock = _Sock(
            b"HTTP/1.1 401 Unauthorized\r\n"
            b"Set-Cookie: session=set-cookie-secret; Path=/\r\n"
            b"Content-Length: 2\r\n\r\n{}"
        )
        (status, headers, _), logged = self._traced(lambda: read_headers(sock))
        self.assertEqual(status, 401)
        self.assertNotIn("set-cookie-secret", logged)
        self.assertIn("Set-Cookie: <redacted>", logged)
        # The parsed headers handed to the caller are unchanged.
        self.assertEqual(headers["set-cookie"], "session=set-cookie-secret; Path=/")

    def test_bad_status_message_redacts_set_cookie(self):
        sock = _Sock(
            b"HTTP/1.1 401 Unauthorized\r\n"
            b"Set-Cookie: session=set-cookie-secret; Path=/\r\n"
            b"Content-Length: 2\r\n\r\n{}"
        )
        with self.assertRaises(WebSocketBadStatusException) as cm:
            _get_resp_headers(sock, success_statuses=(101,))
        self.assertNotIn("set-cookie-secret", str(cm.exception))
        self.assertIn("<redacted>", str(cm.exception))
        self.assertEqual(
            cm.exception.resp_headers["set-cookie"],
            "session=set-cookie-secret; Path=/",
        )



if __name__ == "__main__":
    unittest.main()

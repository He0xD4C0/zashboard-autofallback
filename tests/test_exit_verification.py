"""The HTTPS response must belong to the chosen exit on the live Mixed listener."""

import http.client
import ssl
import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from panel import exit_verification as probe


class ExitVerificationTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.connection = MagicMock()
        self.connection.sock.getsockname.return_value = ("127.0.0.1", 12345)
        self.response = self.connection.getresponse.return_value.__enter__.return_value
        self.response.status = 204
        self.metadata = {"sourceIP": "127.0.0.1", "sourcePort": "12345", "inboundPort": "7897",
                         "host": "www.gstatic.com", "destinationPort": "443", "network": "tcp"}
        self.row = {"chains": ["chosen", "出口"], "metadata": self.metadata}
        self.controller = stack.enter_context(patch.object(probe, "controller"))
        self.make_connection = stack.enter_context(patch.object(probe.http.client, "HTTPSConnection",
                                                             return_value=self.connection))
        self.controller.side_effect = lambda path, **_: (
            {"mixed-port": 7897} if path == "/configs" else {"connections": [self.row]})

    def test_verified_tls_request_through_the_actual_mixed_port(self):
        self.assertIsNone(probe.verify("chosen", "secret"))
        self.assertEqual(self.make_connection.call_args.args, ("127.0.0.1", 7897))
        self.connection.set_tunnel.assert_called_once_with("www.gstatic.com", 443)
        self.assertEqual(self.connection.request.call_args.args, ("GET", "/generate_204"))
        self.assertEqual(self.connection.request.call_args.kwargs["headers"]["Host"], "www.gstatic.com")
        self.connection.close.assert_called_once()

    def test_other_connections_or_a_direct_or_other_leaf_cannot_verify_the_exit(self):
        for key in self.metadata:
            with self.subTest(key=key), patch.dict(self.metadata, {key: "other"}):
                self.assertEqual(probe.verify("chosen", "secret"), "unconfirmed")
        for chain in (["DIRECT"], ["other", "chosen"], []):
            with self.subTest(chain=chain), patch.dict(self.row, chains=chain):
                self.assertEqual(probe.verify("chosen", "secret"), "route" if chain else "unconfirmed")
        self.assertTrue(self.connection.request.called)

    def test_completed_204_required_and_errors_are_sanitized(self):
        for status in (200, 302, 403, 502):
            with self.subTest(status=status):
                self.response.status = status
                self.assertEqual(probe.verify("chosen", "secret"), "http")
        for error, reason in ((TimeoutError(), "timeout"), (ssl.SSLError("private"), "tls"),
                              (http.client.HTTPException("private"), "proxy"), (OSError("private"), "proxy")):
            with self.subTest(reason=reason):
                self.connection.connect.side_effect = error
                self.assertEqual(probe.verify("chosen", "secret"), reason)
        self.controller.side_effect = OSError("private")
        self.assertEqual(probe.verify("chosen", "secret"), "unconfirmed")

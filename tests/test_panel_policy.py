import json
import os
import tempfile
import threading
import unittest
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

from panel import manager, merge


EXIT_PATH = "/proxies/" + quote(merge.EXIT_GROUP, safe="")


class PanelPolicyTests(unittest.TestCase):
    def setUp(self):
        self.clean = ExitStack()
        self.addCleanup(self.clean.close)
        root = Path(self.clean.enter_context(tempfile.TemporaryDirectory()))
        self.clean.enter_context(patch.dict(os.environ, {"MIHOMO_SECRET": "test"}))
        self.clean.enter_context(patch.multiple(manager, DATA=root, RUNTIME=root))
        self.requests = []
        upstream_requests = self.requests

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_selection(self):
                size = int(self.headers.get("Content-Length", 0))
                upstream_requests.append((self.command, self.path, self.rfile.read(size)))
                self.send_response(204)
                self.end_headers()

            do_PUT = do_selection
            do_DELETE = do_selection

        upstream = self.start_server(Upstream)
        self.clean.enter_context(patch.object(manager, "API", upstream))
        self.core = manager.CoreManager()
        self.core.phase = "running"
        self.panel = self.start_server(manager.Handler, self.core)
        self.opener = build_opener(ProxyHandler({}))

    def start_server(self, handler, core=None):
        server = self.clean.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        server.core = core
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.clean.callback(thread.join)
        self.clean.callback(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def request(self, path, method="GET", body=None, auth=True, origin=None):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer test"
        if origin:
            headers["Origin"] = origin
        data = json.dumps(body).encode() if body is not None else None
        request = Request(self.panel + path, data=data, headers=headers, method=method)
        with self.opener.open(request, timeout=3) as response:
            return response.status, json.load(response) if response.status != 204 else None

    def test_manual_selection_locked_by_default_and_unlocked_setting_survives_restart(self):
        self.assertTrue(self.request("/autofallback/core")[1]["autoFallback"])
        for method, body in (("PUT", {"name": "backup"}), ("DELETE", None)):
            with self.assertRaises(HTTPError) as blocked:
                self.request(EXIT_PATH, method, body)
            self.assertEqual(blocked.exception.code, 409)
        self.assertEqual(self.requests, [])

        self.assertEqual(self.request("/autofallback/policy", "POST", {"autoFallback": False}),
                         (200, {"autoFallback": False}))
        self.assertFalse(manager.CoreManager().snapshot()["autoFallback"])
        self.assertEqual(self.request(EXIT_PATH, "PUT", {"name": "backup"}), (204, None))
        self.assertEqual(self.request(EXIT_PATH, "DELETE"), (204, None))

        self.assertEqual(self.request("/autofallback/policy", "POST", {"autoFallback": True}),
                         (200, {"autoFallback": True}))
        self.assertEqual(self.requests, [
            ("PUT", EXIT_PATH, b'{"name": "backup"}'),
            ("DELETE", EXIT_PATH, b""),
            ("DELETE", EXIT_PATH, b""),
        ])
        self.assertTrue(manager.CoreManager().snapshot()["autoFallback"])

    def test_policy_requires_valid_same_origin_authenticated_request(self):
        for body, auth, origin, code in (({"autoFallback": False}, False, None, 401),
                                         ({"autoFallback": False}, True, "https://other.test", 403),
                                         ({"autoFallback": 0}, True, self.panel, 400)):
            with self.assertRaises(HTTPError) as rejected:
                self.request("/autofallback/policy", "POST", body, auth, origin)
            self.assertEqual(rejected.exception.code, code)
        self.assertTrue(self.core.snapshot()["autoFallback"])
        self.assertEqual(self.requests, [])

    def test_startup_clears_old_fixed_selection_before_reporting_running(self):
        process = Mock()
        with (patch.object(self.core, "spawn", return_value=process),
              patch.multiple(manager, read_config=Mock(return_value={}), wait_ready=Mock())):
            self.core.start_core("mihomo", "v1.19.33")
        self.assertEqual(self.requests, [("DELETE", EXIT_PATH, b"")])
        self.assertEqual(self.core.snapshot()["status"], "running")

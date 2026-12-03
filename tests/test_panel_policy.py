import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

from panel import control_plane, managed_nodes, manager, merge


EXIT_PATH = "/proxies/" + quote(merge.EXIT_GROUP, safe="")
MIHOMO_TEST_BIN = os.environ.get("MIHOMO_TEST_BIN")


class PanelPolicyTests(unittest.TestCase):
    def setUp(self):
        self.clean = ExitStack()
        self.addCleanup(self.clean.close)
        root = Path(self.clean.enter_context(tempfile.TemporaryDirectory()))
        self.clean.enter_context(patch.dict(os.environ, {
            "MIHOMO_SECRET": "test", "PANEL_MANAGED_SINGLE_NODE": "0", "WATCHDOG_INTERVAL": "300",
        }))
        self.clean.enter_context(patch.multiple(manager, DATA=root, RUNTIME=root))
        self.clean.enter_context(patch.object(control_plane, "DATA", root))
        self.clean.enter_context(patch.object(control_plane.rulesets, "editable_document", return_value={}))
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
        self.clean.enter_context(patch.object(manager, "API", f"http://127.0.0.1:{upstream.server_port}"))
        self.core = manager.CoreManager()
        self.core.phase = "running"
        self.server = self.start_server(manager.Handler, self.core)
        self.panel = f"http://127.0.0.1:{self.server.server_port}"
        self.opener = build_opener(ProxyHandler({}))

    def start_server(self, handler, core=None):
        server = self.clean.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        server.core = core
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.clean.callback(thread.join)
        self.clean.callback(server.shutdown)
        return server

    def enable_managed(self, default_interval="300"):
        os.environ.update(PANEL_MANAGED_SINGLE_NODE="1", WATCHDOG_INTERVAL=default_interval)
        self.core = self.server.core = manager.CoreManager()
        self.core.phase = "running"
        return self.core.managed.revisions()["revision"]

    def request(self, path, method="GET", body=None, auth=True, origin=None, extra_headers=None):
        headers = {"Content-Type": "application/json", **(extra_headers or {})}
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


    def test_browser_can_save_policy_when_proxy_strips_public_port(self):
        revision = self.enable_managed()
        path = "/autofallback/nodes"
        change = {"action": "mode", "enabled": False, "revision": revision}
        public = "https://panel.example:8443"
        for origin, host, site in (
            (public, "panel.example", None),
            (public, "panel.example", "same-site"),
            (public, "panel.example", "cross-site"),
            (public, "panel.example:443", "same-origin"),
            ("https://other.example:8443", "panel.example", "same-origin"),
            ("https://panel.example:invalid", "panel.example", "same-origin"),
            ("null", "panel.example", "same-origin"),
        ):
            with self.subTest(origin=origin, host=host, site=site):
                headers = {"Host": host, "X-Forwarded-Host": "panel.example:8443"}
                if site:
                    headers["Sec-Fetch-Site"] = site
                with self.assertRaises(HTTPError) as rejected:
                    self.request(path, "POST", change, origin=origin, extra_headers=headers)
                self.assertEqual(rejected.exception.code, 403)
                self.assertTrue(self.request(path)[1]["autoFallback"])
        self.assertEqual(self.request(path, "POST", change, origin=public, extra_headers={
            "Host": "panel.example", "Sec-Fetch-Site": "same-origin",
        }), (200, {"job": None}))
        self.assertFalse(self.request(path)[1]["autoFallback"])

    def test_rule_publish_rejects_missing_preview_and_old_revision_over_http(self):
        revision = self.enable_managed()
        self.core.state["current"] = "v1.19.33"
        managed = self.core.managed
        managed._store({**managed.state, "published": managed.state["draft"]})
        path = "/autofallback/rules"
        self.assertEqual(self.request(path, "POST", {"action": "validate-local-rule",
                                                     "index": 0, "rule": "DOMAIN,,DIRECT",
                                                     "revision": revision}),
                         (200, {"valid": False, "error": "domain"}))
        self.request(path, "POST", {"action": "local-rules", "rules": ["DOMAIN,test.example,DIRECT"],
                                    "revision": revision})
        self.assertTrue(self.request("/autofallback/core")[1]["rulesPending"])
        self.assertTrue(self.request("/autofallback/subscriptions")[1]["rulesPending"])
        for payload in ({"revision": revision + 1}, {"revision": revision, "previewId": "old"},
                        {"revision": revision + 1, "previewId": "unknown"}):
            with self.subTest(payload=payload), self.assertRaises(HTTPError) as rejected:
                self.request("/autofallback/core", "POST", {"action": "apply", **payload})
            self.assertEqual(rejected.exception.code, 409)
        self.assertIsNone(self.core.active)

    def test_mode_and_interval_can_change_during_background_health_round(self):
        revision = self.enable_managed(default_interval="600")
        path = "/autofallback/nodes"
        self.assertEqual(self.request(path)[1]["fallbackIntervalSeconds"], 600)
        self.core.active = "busy"
        self.core.jobs["busy"] = manager.Job("managed-probe")
        self.assertFalse(self.request("/autofallback/core")[1]["nodeSelectionBusy"])
        change = {"action": "mode", "enabled": False, "revision": revision}
        self.assertEqual(self.request(path, "POST", change), (200, {"job": None}))

        interval = {"action": "interval", "seconds": 120, "revision": revision}
        with patch.object(manager.time, "monotonic", return_value=1000):
            self.assertEqual(self.request(path, "POST", interval), (200, {"job": None}))
        self.assertEqual(self.core.next_watchdog, 1120)
        self.assertEqual(self.request(path)[1]["fallbackIntervalSeconds"], 120)
        self.assertEqual(self.core.managed.health.freshness_seconds, 180)
        restarted = manager.CoreManager()
        self.assertEqual(restarted.node_status()["fallbackIntervalSeconds"], 120)
        self.assertEqual(restarted.managed.health.freshness_seconds, 180)
        self.assertFalse(restarted.snapshot()["autoFallback"])

        self.core.jobs["busy"] = manager.Job("managed-select")
        self.assertTrue(self.request("/autofallback/core")[1]["nodeSelectionBusy"])
        with self.assertRaises(HTTPError) as rejected:
            self.request(path, "POST", {**change, "enabled": True})
        self.assertEqual(rejected.exception.code, 409)
        self.assertFalse(self.request(path)[1]["autoFallback"])

    def test_interval_rejects_invalid_values_and_retains_last_setting(self):
        revision = self.enable_managed()
        path = "/autofallback/nodes"
        for value in (None, False, 29, 3601, "60", 60.5):
            with self.subTest(value=value), self.assertRaises(HTTPError) as rejected:
                self.request(path, "POST", {"action": "interval", "seconds": value, "revision": revision})
            self.assertEqual(rejected.exception.code, 400)
        self.assertEqual(self.request(path)[1]["fallbackIntervalSeconds"], 300)

    def test_periodic_health_round_uses_saved_interval_from_start_of_round(self):
        self.enable_managed()
        self.core.set_fallback_interval(120)
        self.core.next_watchdog = 1000
        with (patch.object(manager.time, "monotonic", return_value=1000),
              patch.object(manager.threading, "Thread") as worker):
            self.core.tick()
        worker.return_value.start.assert_called_once_with()
        self.assertEqual(self.core.next_watchdog, 1120)
        self.assertEqual(self.core.snapshot()["activeProbe"], {"scope": "pool", "scheduled": True})

    def test_invalid_node_probe_targets_do_not_start_any_job(self):
        revision = self.enable_managed()
        original_deadline = self.core.next_watchdog
        for node_id in (None, "", False, 0, [], {}, "unknown"):
            with self.subTest(node_id=node_id), self.assertRaises(HTTPError) as rejected:
                self.request("/autofallback/nodes", "POST", {"action": "probe", "id": node_id, "revision": revision})
            with rejected.exception as response:
                self.assertEqual(response.code, 400)
                self.assertEqual(json.load(response), {"error": "node not found"})
        self.assertEqual(self.core.jobs, {})
        self.assertEqual(self.core.next_watchdog, original_deadline)

    @unittest.skipUnless(MIHOMO_TEST_BIN, "set MIHOMO_TEST_BIN to run against real Mihomo")
    def test_node_probe_limits_real_mihomo_traffic_to_its_target(self):
        revision = self.enable_managed()
        self.core.state["current"] = "v1.19.33"
        self.core.next_watchdog = 1234
        probes = []

        class HealthProxy(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_CONNECT(self):
                if self.path != "probe.invalid:80":
                    self.send_error(400)
                    return
                probes.append(self.server.node_name)
                self.send_response_only(200)
                self.end_headers()
                self.connection.settimeout(2)
                for _ in range(2):
                    if not self.rfile.readline().startswith(b"HEAD /generate_204 "):
                        return
                    while self.rfile.readline() not in (b"\r\n", b""):
                        pass
                    # Mihomo records whole milliseconds; give the loopback fixture a measurable RTT.
                    time.sleep(0.005)
                    self.wfile.write(b"HTTP/1.1 204 No Content\r\nContent-Length: 0\r\n\r\n")

        proxies = []
        for name in ("Active", "Standby"):
            server = self.start_server(HealthProxy)
            server.node_name = name
            proxies.append({"name": name, "type": "http", "server": "127.0.0.1", "port": server.server_port})
        pool = managed_nodes.build_pool([("fixture", proxies)])
        active, standby = pool
        self.core.managed.state.update(candidates=[node.to_dict() for node in pool], activeId=active.id)

        def run_probe(expected_action, **target):
            status, data = self.request("/autofallback/nodes", "POST", {
                "action": "probe", "revision": revision, **target,
            })
            self.assertEqual(status, 202)
            self.core.worker.join(timeout=20)
            self.assertFalse(self.core.worker.is_alive())
            job = self.request("/autofallback/core?job=" + data["job"])[1]["job"]
            self.assertEqual((job["action"], job["status"]), (expected_action, "ok"), job)
            return self.request("/autofallback/nodes")[1]["nodes"]

        with (
            patch.object(managed_nodes, "HEALTH_URL", "http://probe.invalid/generate_204"),
            patch.object(manager.releases, "executable", return_value=MIHOMO_TEST_BIN),
            patch.object(control_plane.merge, "_score_table", return_value={}),
            patch.object(self.core, "wait_task", return_value=0) as task,
            control_plane.score.scoring_kernel(
                [active.name], "test", proxies=[active.proxy], binary=MIHOMO_TEST_BIN, listeners_enabled=False,
            ) as (live_api, _),
            patch.object(control_plane, "API", live_api),
        ):
            nodes = run_probe(manager.MANAGED_NODE_PROBE, id=standby.id)
            self.assertEqual(set(probes), {"Standby"})
            self.assertEqual([node["health"] for node in nodes], ["unknown", "healthy"])
            self.assertIsNone(nodes[0]["lastChecked"])
            self.assertEqual(self.core.next_watchdog, 1234)
            task.assert_not_called()

            probes.clear()
            nodes = run_probe(manager.MANAGED_NODE_PROBE, id=active.id)
            self.assertEqual(set(probes), {"Active"})
            self.assertEqual([node["health"] for node in nodes], ["healthy", "healthy"])
            self.assertEqual(self.core.next_watchdog, 1234)
            task.assert_not_called()

            probes.clear()
            run_probe("managed-probe")
            self.assertEqual(set(probes), {"Active", "Standby"})
            self.assertNotEqual(self.core.next_watchdog, 1234)
            task.assert_called_once_with("watchdog", MIHOMO_TEST_BIN)

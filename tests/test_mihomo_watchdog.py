"""使用 MIHOMO_TEST_BIN 指定的内核运行回环网络集成测试。"""

import contextlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import datetime
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch

import yaml

from panel import control_plane, jobs, managed_nodes, runtime

WATCHDOG = Path(__file__).resolve().parents[1] / "tools" / "watchdog.py"
MIHOMO_TEST_BIN = os.environ.get("MIHOMO_TEST_BIN")
TARGET = "http://127.0.0.1:9"


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_CONNECT(self):
        self.send_response_only(200, "Connection established")
        self.end_headers()
        request = self.rfile.readline().decode()
        if not request:
            return
        while self.rfile.readline() not in (b"\r\n", b""):
            pass
        path = request.split()[1]
        status, body = "204 No Content", b""
        if path == "/service":
            status, body = "200 OK", self.server.node.encode()
        elif path == "/health" and self.server.fail_health:
            status = "403 Forbidden"
        if delay := getattr(self.server, "delay", None):
            time.sleep(delay)
        self.wfile.write(
            f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )

    def log_message(self, *_):
        pass


@unittest.skipUnless(MIHOMO_TEST_BIN, "set MIHOMO_TEST_BIN to run against a real Mihomo instance")
class MihomoWatchdogTests(unittest.TestCase):
    def test_panel_confirms_three_failures_and_publishes_and_revokes_direct_rule(self):
        class DirectHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"direct")

            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory() as temporary, contextlib.ExitStack() as cleanup:
            root = Path(temporary)
            artifacts, home, probe_home, run, panel_dir = (
                root / name for name in ("artifacts", "cache", "probe", "runtime", "panel")
            )
            for directory in (artifacts, home, probe_home, run, panel_dir):
                directory.mkdir()

            def serve(handler):
                server = cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), handler))
                worker = threading.Thread(target=server.serve_forever)
                worker.start()
                cleanup.callback(worker.join)
                cleanup.callback(server.shutdown)
                return server

            proxies = []
            servers = {}
            for name in ("primary", "backup"):
                server = serve(ProxyHandler)
                server.node, server.fail_health, server.delay = name, False, 0.025
                servers[name] = server
                proxies.append({"name": name, "type": "http", "server": "127.0.0.1", "port": server.server_port})
            direct = serve(DirectHandler)
            with socket.socket() as controller_socket, socket.socket() as mixed_socket:
                for sock in (controller_socket, mixed_socket):
                    sock.bind(("127.0.0.1", 0))
                api_port = controller_socket.getsockname()[1]
                mixed_port = mixed_socket.getsockname()[1]
            api_url = f"http://127.0.0.1:{api_port}"
            token = "isolated-test"
            host = "route.fixture.test"
            target = f"http://{host}:{direct.server_port}"
            config, probe_config = artifacts / "config.yaml", artifacts / "probe-config.yaml"
            local_nodes = root / "local-nodes.yaml"
            local_nodes.write_text(yaml.safe_dump(proxies))
            config.write_text(yaml.safe_dump({"proxies": proxies}))
            (panel_dir / "mihomo-base.yaml").write_text(yaml.safe_dump({
                "mode": "rule", "ipv6": False, "log-level": "info", "hosts": {host: "127.0.0.1"},
            }))
            official = {
                "private_domains": ["+.local"], "private_ips": ["10.0.0.0/8"],
                "overseas_domains": ["+.foreign.test"], "mainland_domains": ["+.mainland.test"],
                "mainland_ips": ["192.0.2.0/24"], "revision": "a" * 40,
            }
            read_controller = partial(runtime.controller, api=api_url, secret=token)
            with (
                patch.dict(os.environ, {"DATA_DIR": str(root), "PANEL_MIGRATION_ACTIVE": "primary"}),
                patch.multiple(
                    control_plane, DATA=root, ARTIFACTS=artifacts, RUNTIME=run, CACHE=home,
                    API=api_url, CONFIG=config, PROBE_CONFIG=probe_config, PROBE_DIR=probe_home,
                    controller=read_controller,
                ),
                patch.multiple(control_plane.merge, API_LISTEN=f"127.0.0.1:{api_port}", API_SECRET=token,
                               MIXED_PORT=mixed_port, TPROXY_PORT="", LOCAL_NODES=local_nodes,
                               SCORES=root / "scores.json"),
                patch.object(control_plane.rulesets, "editable_document", return_value={}),
                patch.object(control_plane.managed_rules, "fetch_official", return_value=official),
                patch.object(managed_nodes, "HEALTH_URL", target + "/health"),
            ):
                panel = control_plane.ManagedControl(root / "subscriptions.yaml", root / "subscription-cache", token)
                panel.activate(MIHOMO_TEST_BIN, initial=True)
                with (root / "kernel.log").open("w") as log:
                    process = subprocess.Popen(runtime.kernel(MIHOMO_TEST_BIN, home, config), stdout=log, stderr=log)
                cleanup.callback(runtime.terminate, process)
                runtime.wait_ready(process, api_url, expected_rules=yaml.safe_load(config.read_text())["rule-providers"],
                                   timeout=5, secret=token)
                group_path = "/proxies/" + quote("出口", safe="")

                def request(path):
                    connection = http.client.HTTPConnection("127.0.0.1", mixed_port, timeout=3)
                    try:
                        connection.request("GET", target + path)
                        response = connection.getresponse()
                        return response.status, response.read()
                    finally:
                        connection.close()

                self.assertEqual(read_controller(group_path)["now"], "primary")
                self.assertEqual(request("/service"), (200, b"primary"))
                self.assertEqual(request("/health"), (204, b""))
                servers["primary"].fail_health = True
                self.assertEqual(request("/health"), (403, b""))
                initial = panel.state["activeId"]
                for round_number in range(1, 4):
                    with self.subTest(round=round_number):
                        reason = panel.health_check(MIHOMO_TEST_BIN, lambda: True)
                        if round_number < 3:
                            self.assertIsNone(reason)
                            self.assertEqual(panel.state["activeId"], initial)
                            self.assertEqual(read_controller(group_path)["now"], "primary")
                        else:
                            self.assertEqual(reason, "hard-failure")
                now = read_controller(group_path)
                self.assertEqual((now["now"], now["all"]), ("backup", ["backup"]))
                self.assertEqual(request("/service"), (200, b"backup"))
                self.assertEqual(request("/health"), (204, b""))
                rounds = json.loads(panel.patrol_path.read_text())["rounds"]
                self.assertEqual([(entry["ok"], entry["unmeasured"]) for entry in rounds], [(1, 0)] * 3)
                latest = rounds[-1]
                self.assertEqual((latest["action"], latest["previous"], latest["selected"]),
                                 ("switched", "primary", "backup"))
                samples = json.loads(panel.health_path.read_text())[initial]["samples"]
                self.assertEqual(len(samples), 3)
                self.assertTrue(all(sample["probeAvailable"] and sample["delayMs"] is None for sample in samples))
                failed, switched, confirmed = map(
                    datetime.fromisoformat, (latest["failedAt"], latest["switchedAt"], latest["confirmedAt"]),
                )
                self.assertAlmostEqual(failed.timestamp(), samples[0]["at"], places=5)
                self.assertLess(failed, switched)
                self.assertLessEqual(switched, confirmed)
                self.assertNotIn("awaitingId", latest)

                exception = f"DOMAIN,{host},出口"
                parent = "DOMAIN-SUFFIX,fixture.test,DIRECT"
                cleanup.callback(panel.clear_rule_preview)

                def review_then_publish(overrides, target, relation=None):
                    panel.edit("rules", {"action": "local-rules", "rules": overrides,
                                         "revision": panel.revisions()["revision"]})
                    revision = panel.revisions()["revision"]
                    before = request("/service")
                    document = panel.preview_rules(MIHOMO_TEST_BIN, revision)
                    self.assertEqual(request("/service"), before)
                    if relation:
                        self.assertEqual(document["conflicts"][0]["relation"], relation)
                    with panel.apply_preview(MIHOMO_TEST_BIN, {"revision": revision,
                                                               "previewId": document["previewId"]}) as preview:
                        panel.activate(MIHOMO_TEST_BIN, revision=revision, preview=preview)
                    self.assertFalse(panel.revisions()["pending"])
                    expected = [row["rule"] for row in document["rows"]]
                    self.assertEqual(expected, yaml.safe_load(config.read_text())["rules"])
                    live = read_controller("/rules")["rules"]
                    self.assertEqual(len(live), len(expected))
                    for position, (rule, line) in enumerate(zip(live, expected), 1):
                        kind, _, payload = line.removesuffix(",no-resolve").rpartition(",")[0].partition(",")
                        with self.subTest(position=position):
                            self.assertEqual(rule["type"].lower(), kind.replace("-", "").lower())
                            if kind == "AND":
                                payload = (payload.replace("),(", ") && (")
                                           .replace("RULE-SET,", "RuleSet,")
                                           .replace("(NOT,((DOMAIN-REGEX,.+)))", "(NOT,(!(DomainRegex,.+)))")
                                           .replace(",no-resolve", ""))
                            self.assertEqual(rule["payload"].lower(), payload.lower())
                            self.assertEqual(rule["proxy"], document["rows"][position - 1]["target"])
                    self.assertEqual(request("/service"), (200, target))
                    return document

                review_then_publish([exception, parent], b"backup", "partial")
                changed = review_then_publish([parent, exception], b"direct", "covered")
                self.assertTrue(any("moved" in row["changes"] for row in changed["diff"]))
                review_then_publish([], b"backup")
                self.assertFalse(panel.journal.exists())

    def test_native_failover_and_observation_preserve_unpinned_selection(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as cleanup:
            root = Path(tmp)
            proxies = []
            servers = {}
            for node in ("primary", "backup"):
                server = cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), ProxyHandler))
                server.node = node
                server.fail_health = False
                servers[node] = server
                worker = threading.Thread(target=server.serve_forever)
                worker.start()
                cleanup.callback(worker.join)
                cleanup.callback(server.shutdown)
                proxies.append({
                    "name": node, "type": "http", "server": "127.0.0.1", "port": server.server_port,
                })
            with socket.socket() as controller_socket, socket.socket() as mixed_socket:
                for sock in (controller_socket, mixed_socket):
                    sock.bind(("127.0.0.1", 0))
                api_port = controller_socket.getsockname()[1]
                mixed_port = mixed_socket.getsockname()[1]
            api_url = f"http://127.0.0.1:{api_port}"
            token = "isolated-test"
            config, journal = root / "config.yaml", root / "run.log"
            health_url = TARGET + "/health"
            config.write_text(yaml.safe_dump({
                "external-controller": f"127.0.0.1:{api_port}", "mixed-port": mixed_port,
                "secret": token, "proxies": proxies, "rules": ["MATCH,Exit"],
                "profile": {"store-selected": True},
                "proxy-groups": [{
                    "name": "Exit", "type": "fallback", "proxies": [p["name"] for p in proxies],
                    "url": health_url, "expected-status": 204, "interval": 1, "lazy": False,
                }],
            }))
            kernel_log = cleanup.enter_context((root / "kernel.log").open("w+"))
            kernel = cleanup.enter_context(subprocess.Popen(
                [MIHOMO_TEST_BIN, "-d", root, "-f", config], stdout=kernel_log, stderr=kernel_log,
            ))

            def stop_kernel():
                if kernel.poll() is None:
                    kernel.terminate()
                    try:
                        kernel.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        kernel.kill()

            cleanup.callback(stop_kernel)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def controller(path, method="GET", data=None):
                headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
                raw = json.dumps(data).encode() if data is not None else None
                request = urllib.request.Request(api_url + path, data=raw, headers=headers, method=method)
                with opener.open(request, timeout=1) as response:
                    return json.load(response) if response.status != 204 else None

            def wait_route(node, fixed=""):
                deadline = time.monotonic() + 6
                while kernel.poll() is None and time.monotonic() < deadline:
                    try:
                        state = controller("/proxies")
                        proxies = state["proxies"]
                        group = proxies["Exit"]
                        sample = proxies[node].get("extra", {}).get(health_url, {})
                        if (group["now"], group["fixed"], sample.get("alive")) == (node, fixed, True):
                            return
                    except OSError:
                        pass
                    time.sleep(0.05)
                kernel_log.seek(0)
                self.fail(f"Mihomo did not select {node}, fixed={fixed!r}\n{kernel_log.read()}")

            def proxy_request():
                connection = http.client.HTTPConnection("127.0.0.1", mixed_port, timeout=2)
                try:
                    connection.request("GET", TARGET + "/service")
                    response = connection.getresponse()
                    return response.status, response.read().decode()
                finally:
                    connection.close()

            def observe():
                env = {
                    **os.environ, "MIHOMO_CONFIG": str(config), "MIHOMO_SECRET": token,
                    "MIHOMO_API": api_url, "RUN_LOG": str(journal),
                }
                run = subprocess.run([sys.executable, str(WATCHDOG)], env=env, capture_output=True,
                                     text=True, timeout=15)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                return json.loads(journal.read_text().splitlines()[-2])

            wait_route("primary")
            self.assertEqual(proxy_request(), (200, "primary"))
            event = observe()
            self.assertEqual((event["node"], event["status"]), ("primary", "healthy"))
            self.assertNotIn("action", event)

            servers["primary"].fail_health = True
            wait_route("backup")
            self.assertEqual(proxy_request(), (200, "backup"))
            event = observe()
            self.assertEqual((event["action"], event["previous"], event["selected"]),
                             ("selection-changed", "primary", "backup"))
            self.assertIs(event["previousProbeAlive"], False)
            wait_route("backup")

            servers["primary"].fail_health = False
            wait_route("primary")
            self.assertEqual(proxy_request(), (200, "primary"))
            event = observe()
            self.assertEqual((event["previous"], event["selected"]), ("backup", "primary"))
            self.assertIs(event["previousProbeAlive"], True)

            controller("/proxies/Exit", "PUT", {"name": "backup"})
            wait_route("backup", fixed="backup")
            self.assertEqual(observe()["node"], "backup")

            scratch = root / "refresh"
            scratch.mkdir()
            with (
                patch.dict(os.environ, {"MIHOMO_SECRET": token}),
                patch.multiple(
                    jobs, CONFIG=config, RUNTIME=root, ARTIFACTS=root, API=api_url,
                    PROBE_CONFIG=root / "probe-config.yaml",
                    stage_sources=lambda _: ([], False), prepare_main=lambda _: None,
                    build_probe=shutil.copyfile, save_subscriptions=lambda _: None,
                ),
                patch.object(jobs.merge, "main", side_effect=lambda path, _: shutil.copyfile(config, path)),
                patch.object(jobs.rulesets, "pin_installed"),
            ):
                self.assertFalse(jobs.refresh(scratch, skip_score=True))
            wait_route("backup", fixed="backup")
            self.assertEqual(proxy_request(), (200, "backup"))
            event = observe()
            self.assertEqual((event["node"], event["status"]), ("backup", "healthy"))
            self.assertNotIn("action", event)

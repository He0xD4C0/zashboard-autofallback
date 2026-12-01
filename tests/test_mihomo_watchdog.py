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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import yaml

from panel import jobs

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
        self.wfile.write(
            f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )

    def log_message(self, *_):
        pass


@unittest.skipUnless(MIHOMO_TEST_BIN, "set MIHOMO_TEST_BIN to run against a real Mihomo instance")
class MihomoWatchdogTests(unittest.TestCase):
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

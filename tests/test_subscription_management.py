"""Persistent and authenticated subscription management."""

import io
import json
import os
import stat
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import yaml

from panel import control_plane, jobs, managed_store, manager, merge, runtime, subscription_preview, subscriptions


MIHOMO_TEST_BIN = os.environ.get("MIHOMO_TEST_BIN")


class SubscriptionVolumeTests(unittest.TestCase):
    @unittest.skipUnless(MIHOMO_TEST_BIN, "set MIHOMO_TEST_BIN to run against real Mihomo")
    def test_preview_waits_for_provider_catalog_and_tests_valid_files(self):
        class Probe(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_HEAD(self):
                time.sleep(0.005)
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()

        transient = [
            {"providers": None},
            {"providers": {}},
            OSError("controller not ready"),
            {"providers": {"preview-source-0": {"updatedAt": "0001-01-01T00:00:00Z"},
                           "preview-source-1": None}},
            {"providers": {"preview-source-0": {"updatedAt": "2026-01-01T00:00:00Z"},
                           "preview-source-1": {"updatedAt": None}}},
        ]
        controller = runtime.controller

        def read_before_ready(path, *args, **kwargs):
            if path == "/providers/proxies" and transient:
                value = transient.pop(0)
                if isinstance(value, OSError):
                    raise value
                return value
            return controller(path, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Probe) as server:
            worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/generate_204"
                source = Path(tmp) / "source.yaml"
                source.write_text(yaml.safe_dump({"proxies": [
                    {"name": "Working", "type": "direct"},
                    {"name": "Invalid", "type": "unsupported-fixture"},
                ]}))
                with (
                    patch.object(runtime, "controller", side_effect=read_before_ready),
                    patch.object(merge, "HEALTH_URL", url),
                ):
                    result = subscription_preview.preview({"name": "fixture", "url": source.as_uri()}, None, MIHOMO_TEST_BIN)
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(transient, [])
        self.assertEqual([node["name"] for node in result["nodes"]], ["Working", "Invalid"])
        self.assertGreater(result["nodes"][0]["delayMs"], 0)
        self.assertIsNone(result["nodes"][1]["delayMs"])

    def test_preview_timeout_is_not_reported_as_unreachable_nodes(self):
        entry = {"name": "example", "url": "https://example.test/sub?token=private"}
        with patch.object(subscriptions.subprocess, "run",
                          return_value=subprocess.CompletedProcess([], 28, stdout=b"")):
            with self.assertRaises(subscription_preview.PreviewError) as failed:
                subscription_preview.preview(entry, None, "mihomo")
        error = failed.exception
        self.assertEqual(error.http_status, 504)
        self.assertEqual(error.response["issue"], {"stage": "download", "code": "timeout"})
        self.assertNotIn("nodes", error.response)
        self.assertNotIn("private", json.dumps(error.response))

    def test_usage_headers_are_taken_from_the_final_http_response(self):
        status, usage = subscriptions.usage_headers(
            b"HTTP/1.1 302 Found\r\nSubscription-Userinfo: expire=2000000000\r\n\r\n"
            b"HTTP/2 200\r\nsUbScRiPtIoN-uSeRiNfO: upload=-1; download=0; expire=0; total=36028797018963968\r\n\r\n"
        )
        self.assertEqual((status, usage), (200, {"downloadBytes": 0}))

    def test_preview_only_resolves_safe_dialer_dependencies(self):
        aliases = {"first": "preview-0", "second": "preview-1"}
        proxies = [{"name": name, "dialer-proxy": dialer} for name, dialer in (
            ("preview-0", "second"), ("preview-1", "first"),
            ("preview-2", subscription_preview.GROUP), ("preview-3", "DIRECT"),
        )]
        subscription_preview.resolve_dialers(proxies, aliases)
        self.assertEqual([proxy["dialer-proxy"] for proxy in proxies],
                         ["REJECT", "preview-0", "REJECT", "DIRECT"])

    def test_preview_uses_last_download_and_keeps_duplicate_display_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = {"name": "example", "url": "https://example.test/sub?token=hidden"}
            saved = Path(tmp) / subscriptions.cache_key(entry)
            saved.write_text(yaml.safe_dump({"proxies": [
                {"name": "节点 / 01", "type": "http"},
                {"name": "节点 / 01", "type": "socks5", "dialer-proxy": "节点 / 01"},
                {"name": "剩余流量 10 GB", "type": "http"},
            ]}))
            with (patch.object(subscriptions, "download", return_value=None),
                  patch.object(subscription_preview, "test_nodes", return_value={"preview-node-0": 123}) as test):
                result = subscription_preview.preview(entry, saved, "mihomo")
            self.assertEqual((result["name"], result["source"]), ("example", "cache"))
            self.assertFalse(result["usageRecorded"])
            self.assertEqual(result["nodes"], [
                {"name": "节点 / 01", "type": "http", "delayMs": 123},
                {"name": "节点 / 01", "type": "socks5", "delayMs": None},
            ])
            self.assertEqual(test.call_args.args[-1][1]["dialer-proxy"], "preview-node-0")

    def test_disabled_source_keeps_the_last_download_without_contributing_nodes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pool = root / "secrets/subscriptions.yaml"
            cache = root / "subscription-cache"
            pool.parent.mkdir()
            cache.mkdir()
            source = root / "node.yaml"
            source.write_text("proxies: [{name: example, type: http, server: 127.0.0.1, port: 9}]")
            entry = {"name": "example", "url": source.as_uri()}
            pool.write_text(yaml.safe_dump({"subscriptions": [entry]}))
            key = subscriptions.cache_key(entry)

            def refresh(name):
                scratch = root / name
                scratch.mkdir()
                with redirect_stdout(io.StringIO()), patch.object(jobs, "DATA", root):
                    sources, degraded = jobs.stage_sources(scratch)
                    jobs.save_subscriptions(scratch)
                return sources, degraded

            sources, degraded = refresh("first")
            self.assertEqual(len(sources), 1)
            self.assertFalse(degraded)
            self.assertEqual(stat.S_IMODE((cache / key).stat().st_mode), 0o600)
            subscriptions.mutate(pool, cache, {"action": "disable", "name": "example"})
            source.unlink()
            self.assertEqual(refresh("disabled"), ([], False))
            self.assertTrue((cache / key).is_file())
            subscriptions.mutate(pool, cache, {"action": "enable", "name": "example"})
            sources, degraded = refresh("reenabled")
            self.assertEqual(len(sources), 1)
            self.assertTrue(degraded)
            subscriptions.mutate(pool, cache, {"action": "delete", "name": "example"})
            self.assertEqual(subscriptions.read_pool(pool), [])
            self.assertFalse((cache / key).exists())

    def test_empty_pool_and_a_small_valid_pool_produce_usable_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config, source = root / "config.yaml", root / "source.yaml"
            fixture_rules = root / "rules.yaml"
            fixture_rules.write_text("rules: ['DOMAIN,example.test,DIRECT']")
            source.write_text("proxies: [{name: example, type: http, server: 127.0.0.1, port: 9}]")
            with patch.multiple(merge, RULESET=str(fixture_rules), API_SECRET="test", LOCAL_NODES="",
                                SCORES=str(root / "scores.json")):
                merge.main(str(config), [])
                idle = yaml.safe_load(config.read_text())
                self.assertEqual(idle["proxies"], [])
                self.assertEqual(idle["proxy-groups"][0]["proxies"], ["REJECT"])
                merge.restore(config)
                merge.main(str(config), [str(source)])
                active = yaml.safe_load(config.read_text())
            self.assertEqual(active["proxy-groups"][0]["proxies"], ["example"])

    def test_pending_changes_prevent_bootstrap_from_reusing_old_nodes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pool = root / "secrets/subscriptions.yaml"
            pool.parent.mkdir()
            pool.write_text("subscriptions: []")
            subscriptions.pending_marker(pool).touch()
            config = root / "config.yaml"
            config.write_text("proxies: [{name: old}]")
            (root / ".config-installed").touch()
            scratch = root / "scratch"
            scratch.mkdir()
            with (
                patch.multiple(jobs, DATA=root, ARTIFACTS=root, CONFIG=config, stage_sources=lambda _: ([], False)),
                patch.multiple(jobs.rulesets, recover=lambda: None, seed=lambda: None, pin_installed=lambda _: None),
                patch.object(jobs.merge, "restore") as restore,
                patch.object(jobs.merge, "main", side_effect=lambda path, _: Path(path).write_text("proxies: []")) as build,
                patch.multiple(jobs, prepare_main=lambda _: None, build_probe=lambda *_: None,
                               atomic_copy=lambda *_: None, save_subscriptions=lambda _: None),
            ):
                jobs.bootstrap(scratch)
            restore.assert_not_called()
            build.assert_called_once_with(str(scratch / "config.yaml"), [])


class SubscriptionApiTests(unittest.TestCase):
    def test_preview_keeps_usage_downloads_results_and_latest_attempt_separate(self):
        fixture_token = "fixture-subscription-secret"
        replies = {"status": 503, "body": "unavailable", "usage": None}

        class SourceHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.send_response(replies["status"])
                if replies["usage"]:
                    self.send_header("Subscription-Userinfo", replies["usage"])
                self.end_headers()
                self.wfile.write(replies["body"].encode())

        with (tempfile.TemporaryDirectory() as tmp,
              ThreadingHTTPServer(("127.0.0.1", 0), SourceHandler) as source_server,
              ThreadingHTTPServer(("127.0.0.1", 0), manager.Handler) as server):
            root = Path(tmp)
            with (
                patch.multiple(manager, DATA=root, RUNTIME=root),
                patch.object(control_plane, "DATA", root),
                patch.object(control_plane.rulesets, "editable_document", return_value={}),
                patch.dict(os.environ, {"MIHOMO_SECRET": "test", "PANEL_MANAGED_SINGLE_NODE": "1"}),
            ):
                server.core = manager.CoreManager()
            server.core.state["current"] = "v1.19.33"
            for app in (source_server, server):
                threading.Thread(target=app.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}/autofallback/subscriptions"
            link = f"http://127.0.0.1:{source_server.server_port}/sub?token={fixture_token}"
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def request(body=None):
                req = urllib.request.Request(url, headers={
                    "Content-Type": "application/json", "Authorization": "Bearer test",
                }, data=json.dumps(body).encode() if body else None)
                try:
                    response = opener.open(req, timeout=15)
                except urllib.error.HTTPError as exc:
                    response = exc
                with response:
                    result = json.load(response)
                    self.assertNotIn(fixture_token, json.dumps(result))
                    return response.status, result

            def current():
                return request()[1]["subscriptions"][0]

            try:
                group_id = managed_store.DEFAULT_GROUP
                self.assertEqual(request({"action": "save-source", "groupId": group_id, "revision": 1,
                                          "name": "Fixture", "enabled": True, "url": link})[0], 200)
                source_id = current()["id"]
                preview = {"action": "preview", "groupId": group_id, "id": source_id, "revision": 2}
                empty = current()["subscriptionMetadata"]
                self.assertEqual(empty, {"lastAttempt": None, "lastPreview": None, "lastSuccessAt": None,
                                         "usage": None, "usageRecorded": False})

                status, failed = request(preview)
                issue = {"stage": "download", "code": "http_error", "status": 503}
                self.assertEqual((status, failed["issue"]), (502, issue))
                self.assertFalse(current()["cached"])
                self.assertEqual(current()["subscriptionMetadata"]["lastAttempt"], {
                    "status": "error", "issue": issue, "checkedAt": failed["checkedAt"], "elapsedMs": failed["elapsedMs"],
                })

                replies.update(status=200, body="proxies: [{name: fixture, type: reject}]",
                               usage=f"Upload=10; download=20; TOTAL=100; expire=2000000000; token={fixture_token}")
                with patch.object(subscription_preview, "test_nodes", return_value={"preview-node-0": 15}):
                    status, success = request(preview)
                self.assertEqual((status, success["source"]), (200, "fresh"))
                usage = {"uploadBytes": 10, "downloadBytes": 20, "totalBytes": 100,
                         "expiresAt": "2033-05-18T03:33:20+00:00"}
                self.assertEqual(success["usage"], usage)
                metadata = current()["subscriptionMetadata"]
                self.assertEqual(metadata["lastSuccessAt"], success["sourceCheckedAt"])
                self.assertEqual(metadata["usage"], usage)
                self.assertTrue(metadata["usageRecorded"])
                self.assertEqual(metadata["lastPreview"]["reachable"], 1)
                self.assertEqual(metadata["lastAttempt"]["status"], "ok")
                self.assertTrue(current()["cached"])
                self.assertFalse(managed_store.source_cache(
                    server.core.managed.cache, server.core.managed.state["draft"]["subscriptions"][0]["sources"][0],
                ).exists(), "preview cannot populate the published configuration's source cache")

                replies.update(body="<html>invalid response</html>", usage=None)
                with patch.object(subscription_preview, "test_nodes", return_value={"preview-node-0": 19}):
                    status, cached = request(preview)
                self.assertEqual((status, cached["source"], cached["usage"]), (200, "cache", usage))
                self.assertEqual(cached["warning"], {"stage": "parse", "code": "invalid_source"})
                self.assertEqual(cached["sourceCheckedAt"], success["sourceCheckedAt"])
                self.assertEqual(current()["subscriptionMetadata"]["lastAttempt"]["source"], "cache")

                replies.update(body="proxies: [{name: fixture, type: reject}]")
                with patch.object(subscription_preview, "test_nodes",
                                  side_effect=subscription_preview.PreviewError("probe", "probe_unavailable")):
                    status, failed = request(preview)
                self.assertEqual(status, 502)
                self.assertEqual(failed["issue"], {"stage": "probe", "code": "probe_unavailable"})
                self.assertEqual(failed["lastResult"], cached)
                latest = current()["subscriptionMetadata"]
                self.assertEqual(latest["lastAttempt"]["checkedAt"], failed["checkedAt"])
                self.assertEqual(latest["lastPreview"]["checkedAt"], cached["checkedAt"])
                self.assertIsNone(latest["usage"], "valid fetch with no usage headers replaces previous usage")
                self.assertTrue(latest["usageRecorded"])
                self.assertTrue(current()["cached"])

                replies.update(status=503)
                status, failed = request({**preview, "url": f"{link}&draft=true", "name": "Draft"})
                self.assertEqual(status, 502)
                self.assertNotIn("lastResult", failed)
                self.assertEqual(current()["subscriptionMetadata"], latest, "a draft preview cannot overwrite saved history")

                self.assertEqual(request({"action": "save-source", "groupId": group_id, "id": source_id,
                                          "revision": 2, "name": "Fixture", "enabled": True,
                                          "url": f"{link}&rotated=true"})[0], 200)
                self.assertFalse(current()["cached"])
                self.assertEqual(current()["subscriptionMetadata"], empty)
            finally:
                for app in (source_server, server):
                    app.shutdown()

    def test_authorized_mutation_persists_secret_without_returning_it(self):
        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), manager.Handler) as server:
            root = Path(tmp)
            with patch.multiple(manager, DATA=root, RUNTIME=root), patch.dict(os.environ, {"MIHOMO_SECRET": "test"}):
                server.core = manager.CoreManager()
            server.core.phase = "running"
            url = f"http://127.0.0.1:{server.server_port}/autofallback/subscriptions"
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            thread = threading.Thread(target=server.serve_forever)
            thread.start()

            def request(body=None, *, authorized=True):
                headers = {"Content-Type": "application/json"}
                if authorized:
                    headers["Authorization"] = "Bearer test"
                req = urllib.request.Request(url, headers=headers, data=json.dumps(body).encode() if body else None)
                with opener.open(req, timeout=2) as response:
                    return response.status, json.load(response)

            try:
                for body in (None, {"action": "delete", "name": "example"},
                             {"action": "preview", "name": "example"}):
                    with self.assertRaises(urllib.error.HTTPError) as unauthorized:
                        request(body, authorized=False)
                    self.assertEqual(unauthorized.exception.code, 401)
                source = {"action": "add", "name": "example", "url": "https://example.test/sub?token=hidden"}
                with patch.object(server.core, "submit", return_value="refresh-job") as submit:
                    status, result = request(source)
                    self.assertEqual((status, result), (202, {"job": "refresh-job"}))
                    submit.assert_called_once_with("refresh", skip_score=True)
                _, data = request()
                self.assertEqual(data["subscriptions"], [
                    {"name": "example", "enabled": True, "host": "example.test", "cached": False},
                ])
                self.assertTrue(data["pending"])
                self.assertNotIn("hidden", json.dumps(data))
                pool = server.core.subscription_pool
                self.assertIn("token=hidden", pool.read_text())
                self.assertEqual(stat.S_IMODE(pool.stat().st_mode), 0o600)
                replacement = {"action": "edit", "name": "example", "url": "https://example.net/sub?token=other"}
                with patch.object(server.core, "submit", return_value="refresh-job") as submit:
                    self.assertEqual(request(replacement), (202, {"job": "refresh-job"}))
                    submit.assert_called_once_with("refresh", skip_score=True)
                self.assertIn("token=other", pool.read_text())
                self.assertNotIn("token=hidden", pool.read_text())
                _, data = request()
                self.assertEqual(data["subscriptions"], [
                    {"name": "example", "enabled": True, "host": "example.net", "cached": False},
                ])
                self.assertNotIn("token=other", json.dumps(data))

                server.core.phase = "stopped"
                server.core.state["current"] = "v1.19.33"
                result = {"name": "example", "source": "fresh", "nodes": []}
                saved = server.core.subscription_cache / subscriptions.cache_key(replacement)
                with patch.object(subscription_preview, "preview", return_value=result) as preview:
                    self.assertEqual(request({"action": "preview", "name": "example"}), (200, result))
                    self.assertEqual(preview.call_args.args[:2], (
                        {"name": "example", "url": replacement["url"], "enabled": True}, saved,
                    ))
                    draft = "https://draft.test/sub"
                    self.assertEqual(request({"action": "preview", "name": "example", "url": draft}), (200, result))
                    self.assertEqual(preview.call_args.args[:2], ({"name": "example", "url": draft}, None))
                self.assertNotIn(draft, pool.read_text())
                with self.assertRaises(urllib.error.HTTPError) as unsupported:
                    request({"action": "add", "name": "file", "url": "file:///data/secrets/private"})
                self.assertEqual(unsupported.exception.code, 400)
            finally:
                server.shutdown()
                thread.join()

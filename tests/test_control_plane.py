"""Exercise managed publication against private, temporary artifacts."""

import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

from panel import control_plane, managed_nodes, runtime, subscriptions


def proxy(name, port):
    return {"name": name, "type": "socks5", "server": "127.0.0.1", "port": port}


class RuntimeReadinessTests(unittest.TestCase):
    def test_wait_ready_retries_while_rule_providers_are_null(self):
        core = Mock()
        core.poll.return_value = None
        version = {"version": "v1.19.33"}
        responses = [version, {"providers": None}, version, {"providers": {"mainland": {"ruleCount": 1}}}]
        with patch.object(runtime, "controller", side_effect=responses) as read, patch.object(runtime.time, "sleep"):
            runtime.wait_ready(core, expected_rules=["mainland"], timeout=1)
        self.assertEqual(read.call_count, 4)


class ControlPlaneTests(unittest.TestCase):
    def setUp(self):
        cleanup = ExitStack()
        self.addCleanup(cleanup.close)
        self.root = Path(cleanup.enter_context(tempfile.TemporaryDirectory()))
        artifacts, runtime, cache, probe_home, legacy_cache = (
            self.root / part for part in ("artifacts", "runtime", "cache", "probe", "subscription-cache")
        )
        for path in (artifacts, runtime, cache, probe_home, legacy_cache):
            path.mkdir()
        self.main_path = artifacts / "config.yaml"
        self.probe_path = artifacts / "probe-config.yaml"
        self.legacy_pool = self.root / "subscriptions.yaml"
        self.legacy_cache = legacy_cache
        self.first = proxy("first", 1081)
        self.backup = proxy("preferred", 1082)
        self.source = {"name": "legacy", "url": "https://fixture.example/sub?token=private-token"}
        self.legacy_pool.write_text(yaml.safe_dump({"subscriptions": [self.source]}))
        self.saved_subscription = legacy_cache / subscriptions.cache_key(self.source)
        self.saved_subscription.write_text(yaml.safe_dump({"proxies": [self.first, self.backup]}))
        self.main_path.write_text(yaml.safe_dump({
            "proxies": [self.first, self.backup], "rules": ["MATCH,出口"], "secret": "fixture",
            "proxy-groups": [{"name": "出口", "type": "fallback", "proxies": ["first", "preferred"]}],
        }, allow_unicode=True))
        self.probe_path.write_text(yaml.safe_dump({"proxies": [self.first, self.backup]}))
        self.official = {
            "private_domains": ["+.local"], "private_ips": ["10.0.0.0/8"],
            "overseas_domains": ["+.foreign.example"], "mainland_domains": ["+.mainland.example"],
            "mainland_ips": ["192.0.2.0/24"], "revision": "a" * 40,
        }
        cleanup.enter_context(patch.multiple(
            control_plane, DATA=self.root, ARTIFACTS=artifacts, RUNTIME=runtime, CACHE=cache,
            CONFIG=self.main_path, PROBE_CONFIG=self.probe_path, PROBE_DIR=probe_home,
        ))
        cleanup.enter_context(patch.object(control_plane.rulesets, "editable_document", return_value={
            "local-rules": ["DOMAIN,old.example,DIRECT", "RULE-SET,unsupported,REJECT"],
        }))
        cleanup.enter_context(patch.object(control_plane.merge, "_local_nodes", return_value=[]))
        cleanup.enter_context(patch.object(control_plane.merge, "read_startup_template", return_value={"mode": "rule"}))
        cleanup.enter_context(patch.object(control_plane.merge, "API_SECRET", "fixture"))
        cleanup.enter_context(patch.object(control_plane.managed_rules, "fetch_official", return_value=self.official))
        cleanup.enter_context(patch.object(control_plane.subscriptions, "download", return_value=None))
        self.exit_verification = cleanup.enter_context(patch.object(control_plane.exit_verification, "verify", return_value=None))
        self.check_configs = cleanup.enter_context(patch.object(control_plane.jobs, "check"))
        cleanup.enter_context(patch.dict(os.environ, {"PANEL_MIGRATION_ACTIVE": "preferred"}))
        self.panel = self.open_panel()

    def open_panel(self):
        return control_plane.ManagedControl(self.legacy_pool, self.legacy_cache, "fixture")

    def config(self):
        return yaml.safe_load(self.main_path.read_text())

    def migrate(self):
        self.panel.activate("fake-binary", initial=True)
        return managed_nodes.find_node(self.panel.pool(), self.panel.state["activeId"])

    def test_migration_preserves_fixed_selection_and_all_probe_candidates(self):
        active = self.migrate()
        self.assertEqual(active.name, "preferred")
        self.assertEqual(self.panel.state["preferredId"], active.id)
        self.assertEqual(self.config()["proxies"], [self.backup])
        self.assertEqual(self.config()["proxy-groups"], [{
            "name": "出口", "type": "select", "proxies": ["preferred"],
        }])
        self.assertEqual(yaml.safe_load(self.probe_path.read_text())["proxies"], [self.first, self.backup])
        self.assertEqual(self.panel.state["draft"]["localRules"], ["DOMAIN,old.example,DIRECT"])
        self.assertEqual(self.panel.state["draft"]["unappliedLocalRules"], ["RULE-SET,unsupported,REJECT"])
        self.assertEqual(self.check_configs.call_count, 2)
        reopened = self.open_panel()
        self.assertEqual(reopened.state["activeId"], active.id)
        self.assertEqual([node.name for node in reopened.pool()], ["first", "preferred"])

    def test_listing_redacts_source_secrets_and_stale_edits_do_not_publish(self):
        active = self.migrate()
        initial = self.panel.listing("subscriptions")
        self.assertEqual(initial["subscriptions"][0]["host"], "fixture.example")
        self.assertNotIn("private-token", str(initial))
        self.assertNotIn("url", initial["subscriptions"][0])
        before = self.main_path.read_bytes()
        self.panel.edit("subscriptions", {"action": "save-group", "name": "Backup group",
                                         "revision": initial["revision"]})
        edited = self.panel.listing("subscriptions")
        self.assertTrue(edited["pending"])
        self.assertEqual(edited["groups"][-1]["name"], "Backup group")
        self.assertEqual(self.open_panel().state["activeId"], active.id)
        with self.assertRaisesRegex(RuntimeError, "settings changed"):
            self.panel.edit("subscriptions", {"action": "save-group", "name": "Stale request",
                                             "revision": initial["revision"]})
        self.assertEqual(self.main_path.read_bytes(), before)

    def test_rule_preview_pins_the_downloaded_rules_and_requires_current_snapshot(self):
        chosen = self.migrate()
        self.addCleanup(self.panel.clear_rule_preview)
        baseline = self.config()
        state = self.panel.state
        # Older installed state contains no compiler metadata.
        self.panel._store({key: value for key, value in state.items()
                           if key not in ("routingFingerprint", "ruleOrigins")})
        self.panel.edit("subscriptions", {"action": "save-group", "name": "Next", "revision": 1})
        self.assertIsNone(self.panel.check_rule_preview("old", {"revision": 2}))
        overrides = ["DOMAIN,www.example.org,出口", "DOMAIN-SUFFIX,example.org,DIRECT"]
        self.panel.edit("rules", {"action": "local-rules", "rules": overrides, "revision": 2})
        self.assertTrue(self.panel.revisions()["rulesPending"])
        with self.assertRaisesRegex(RuntimeError, "Preview the pending"):
            self.panel.check_rule_preview("old", {"revision": 3})
        reviewed = self.panel.preview_rules("old", 3)
        payload = {"revision": 3, "previewId": reviewed["previewId"]}
        self.assertTrue(reviewed["subscriptionsPending"])
        self.assertEqual(reviewed["conflicts"], [{"first": 1, "second": 2, "target": "出口", "relation": "partial"}])
        self.assertEqual(self.config(), baseline)
        with self.assertRaisesRegex(RuntimeError, "stale"):
            self.panel.check_rule_preview("newer-binary", payload)
        newer = {**self.official, "mainland_domains": ["new.example"], "revision": "b" * 40}
        with patch.object(self.panel, "_pick", return_value=chosen), \
                patch.object(self.panel, "_official", return_value=(newer, None)) as upstream, \
                patch.object(control_plane.reload, "reload", return_value=0), patch.object(self.panel, "_verify_live"), \
                self.panel.apply_preview("old", payload) as chosen_preview:
            self.panel.activate("old", revision=3, preview=chosen_preview)
        upstream.assert_not_called()
        self.assertEqual(self.config()["rule-providers"]["managed-mainland-domains"]["payload"],
                         self.official["mainland_domains"])
        self.assertEqual(self.config()["rules"], [row["rule"] for row in reviewed["rows"]])
        self.assertFalse(self.panel.revisions()["rulesPending"])
        with self.assertRaisesRegex(RuntimeError, "stale"):
            self.panel.check_rule_preview("old", payload)

    def test_preview_warns_about_rule_cache_and_rejects_stale_draft(self):
        self.migrate()
        self.addCleanup(self.panel.clear_rule_preview)
        rule_url = "https://fixture.example/domains?token=private-token"
        self.panel.edit("rules", {"action": "save-group", "name": "Example", "revision": 1})
        group = self.panel.state["draft"]["rules"][0]
        self.panel.edit("rules", {"action": "save-source", "groupId": group["id"], "name": "Domains",
                                  "url": rule_url, "revision": 2})
        source = self.panel.state["draft"]["rules"][0]["sources"][0]
        destination = control_plane.managed_store.source_cache(self.panel.cache, source)
        with patch.object(control_plane.rulesets, "get", side_effect=OSError("secret")):
            with self.assertRaisesRegex(RuntimeError, "Domains has no usable cached rules"):
                self.panel.preview_rules("old", 3)
            destination.write_text("example.net")
            reviewed = self.panel.preview_rules("old", 3)
        self.assertEqual(reviewed["warnings"], [{"source": "Domains", "group": "Example"}])
        self.assertNotIn("private-token", str(reviewed))
        payload = {"revision": 3, "previewId": reviewed["previewId"]}
        with patch.object(control_plane.time, "monotonic", return_value=self.panel._preview.expires + 1):
            with self.assertRaisesRegex(RuntimeError, "expired"):
                self.panel.check_rule_preview("old", payload)
        state = self.panel.state
        self.panel._store({**state, "routingFingerprint": "different"})
        with self.assertRaisesRegex(RuntimeError, "stale"):
            self.panel.check_rule_preview("old", payload)
        self.panel.edit("rules", {"action": "local-rules", "rules": ["DOMAIN,new.example,DIRECT"], "revision": 3})
        with self.assertRaisesRegex(RuntimeError, "settings changed"):
            self.panel.check_rule_preview("old", {"revision": 3, "previewId": reviewed["previewId"]})

    def test_local_validation_is_non_mutating_and_preserves_overlapping_rules(self):
        self.migrate()
        rules = ["DOMAIN-SUFFIX,example.org,DIRECT", "DOMAIN,app.example.org,出口",
                 "DOMAIN,app.example.org,DIRECT", "IP-CIDR,192.0.2.0/24,DIRECT", "IP-CIDR,192.0.2.16/28,出口",
                 "DOMAIN,app.example.org,DIRECT"]
        self.panel.edit("rules", {"action": "local-rules", "rules": rules, "revision": 1})
        for entry, code in [("DOMAIN,,DIRECT", "domain"), ("IP-CIDR,192.0.2.1/24,DIRECT", "cidr"),
                            ("GEOIP,CN,DIRECT", "type"), ("DOMAIN,a.test,REJECT", "target")]:
            result = self.panel.validate_local_rule({"revision": 2, "index": 2, "rule": entry})
            self.assertEqual(result, {"valid": False, "error": code})
        validation = self.panel.validate_local_rule({"revision": 2, "index": 2, "rule": rules[2]})
        self.assertEqual([pair["relation"] for pair in validation["conflicts"]], ["covered", "same-condition", "duplicate"])
        self.assertEqual(self.panel.revisions()["revision"], 2)
        self.assertEqual(len(self.panel.listing("rules")["localRules"]), 6)

    def test_live_selection_replaces_only_the_active_node(self):
        self.migrate()
        before = self.config()
        probe = self.probe_path.read_bytes()
        first = managed_nodes.find_node(self.panel.pool(), legacy_name="first")
        with patch.object(control_plane.reload, "reload", return_value=0) as reload, \
                patch.object(self.panel, "_verify_live") as verify:
            self.panel.switch("fake-binary", first, preferred=True)
        verify.assert_called_once()
        reload.assert_called_once()
        self.assertEqual(self.config(), {**before, "proxies": [self.first], "proxy-groups": [{
            "name": "出口", "type": "select", "proxies": ["first"],
        }]})
        self.assertEqual(self.probe_path.read_bytes(), probe)
        self.assertEqual(self.open_panel().state["preferredId"], first.id)
        self.assertEqual(len(self.panel.pool()), 2)

    def test_failed_https_switch_can_restore_the_previous_exit_and_preference(self):
        previous = self.migrate()
        first = self.panel.pool()[0]
        self.panel._store({**self.panel.state, "preferredId": None})
        def failed_request(name, secret):
            self.assertEqual(self.panel.nodes(False)["exitVerification"]["status"], "pending")
            return "tls"

        self.exit_verification.side_effect = failed_request
        with patch.object(control_plane.reload, "reload", return_value=0), patch.object(self.panel, "_verify_live"):
            self.panel.switch("fixture", first, preferred=True)
            result = self.open_panel().nodes(False)
            self.assertEqual((result["activeId"], result["preferredId"]), (first.id, first.id))
            failure = result["exitVerification"]
            self.assertEqual((failure["nodeId"], failure["previousId"], failure["reason"], failure["status"]),
                             (first.id, previous.id, "tls", "failed"))
            self.assertTrue(failure["checkedAt"])
            self.assertNotIn("previousPreferredId", failure)
            self.panel.switch("fixture", first, preferred=True)
            retry = self.panel.nodes(False)["exitVerification"]
            self.assertNotEqual(retry["selectionId"], failure["selectionId"])
            self.assertEqual(retry["previousId"], previous.id)
            with self.assertRaisesRegex(RuntimeError, "selection has changed"):
                self.panel.switch("fixture", previous, preferred=True, rollback_of=failure["selectionId"])
            self.exit_verification.side_effect = None
            self.panel.switch("fixture", previous, preferred=True, rollback_of=retry["selectionId"])
            restored = self.panel.nodes(False)
            self.assertEqual((restored["activeId"], restored["preferredId"]), (previous.id, None))
            self.assertEqual(restored["exitVerification"]["status"], "verified")
            with self.assertRaisesRegex(RuntimeError, "selection has changed"):
                self.panel.check_rollback(retry["selectionId"], previous.id)
            self.panel.switch("fixture", first)
            self.assertIsNone(self.panel.nodes(False)["exitVerification"])

    def test_interrupted_verification_is_recoverable_after_panel_restart(self):
        previous = self.migrate()
        first = self.panel.pool()[0]
        self.exit_verification.side_effect = KeyboardInterrupt
        with (patch.object(control_plane.reload, "reload", return_value=0),
              patch.object(self.panel, "_verify_live"), self.assertRaises(KeyboardInterrupt)):
            self.panel.switch("fixture", first, preferred=True)
        reopened = self.open_panel()
        check = reopened.nodes(False)["exitVerification"]
        self.assertEqual((check["status"], check["reason"], check["previousId"]),
                         ("failed", "interrupted", previous.id))
        reopened.check_rollback(check["selectionId"], previous.id)

    def test_running_health_round_uses_the_mode_saved_while_probing(self):
        active = self.migrate()
        backup = next(node for node in self.panel.pool() if node.id != active.id)
        for now in (300, 600):
            self.panel.health.observe(active, 1200, now=now)
            self.panel.health.observe(backup, 250, now=now)
        enabled = False

        def probe(*args, **kwargs):
            nonlocal enabled
            enabled = True
            return 900, [(active, 1200, True), (backup, 250, True)]

        with (patch.object(self.panel, "_probe", side_effect=probe),
              patch.object(self.panel, "switch") as switch,
              patch.object(managed_nodes, "probe_node", return_value=250)):
            self.assertEqual(self.panel.health_check("fake-binary", lambda: enabled), "sustained-degradation")
        switch.assert_called_once_with("fake-binary", backup)

    def test_failed_live_verification_reloads_and_keeps_the_previous_revision(self):
        active = self.migrate()
        previous = self.main_path.read_bytes()
        first = managed_nodes.find_node(self.panel.pool(), legacy_name="first")
        loaded = []

        def reload(api, secret, path, **options):
            loaded.append(yaml.safe_load(Path(path).read_text())["proxies"][0]["name"])
            return 0

        with patch.object(control_plane.reload, "reload", side_effect=reload), \
                patch.object(self.panel, "_verify_live", side_effect=RuntimeError("candidate failed")):
            with self.assertRaisesRegex(RuntimeError, "candidate failed"):
                self.panel.switch("fake-binary", first, preferred=True)
        self.assertEqual(loaded, ["first", "preferred"])
        self.assertEqual(self.main_path.read_bytes(), previous)
        self.assertEqual(self.open_panel().state["activeId"], active.id)
        self.assertFalse(self.panel.journal.exists())

    def test_failed_patrol_switch_persists_attempt_and_sanitizes_the_error(self):
        active = self.migrate()
        backup = next(node for node in self.panel.pool() if node.id != active.id)
        previous = self.main_path.read_bytes()
        for now in (300, 600):
            self.panel.health.observe(active, None, now=now)
            self.panel.health.observe(backup, 35, now=now)
        results = (900, [(active, None, True), (backup, 35, True)])
        with (patch.object(self.panel, "_probe", return_value=results),
              patch.object(control_plane.reload, "reload", return_value=0) as reload,
              patch.object(self.panel, "_verify_live", side_effect=RuntimeError("private-token")),
              patch.object(managed_nodes, "probe_node") as confirm):
            with self.assertRaisesRegex(RuntimeError, "^Mihomo could not activate the candidate exit$"):
                self.panel.health_check("fake-binary", lambda: False)
        self.assertEqual(reload.call_count, 2)
        confirm.assert_not_called()
        self.assertEqual(self.main_path.read_bytes(), previous)
        self.assertEqual(self.open_panel().state["activeId"], active.id)
        row, = self.panel._patrol_history()
        self.assertEqual(row["action"], "switch-failed")
        self.assertEqual((row["candidates"], row["ok"], row["unmeasured"]), (2, 1, 0))
        self.assertEqual((row["previous"], row["attempted"]), (active.name, backup.name))
        self.assertEqual(row["reason"], "hard-failure")
        self.assertEqual(row["failedAt"], subscriptions.timestamp(300))
        self.assertTrue(row["attemptedAt"])
        self.assertFalse({"selected", "switchedAt", "confirmedAt"} & row.keys())
        self.assertNotIn("private-token", self.panel.patrol_path.read_text())

    def test_failed_rule_only_publication_rolls_back_even_with_unchanged_node_state(self):
        self.migrate()
        previous = self.config()
        updated = {**previous, "rules": ["DOMAIN,staged.example,DIRECT", *previous["rules"]]}
        candidate = self.root / "staged.yaml"
        candidate.write_text(yaml.safe_dump(updated, allow_unicode=True))
        loaded = []

        def reload(api, secret, path, **options):
            loaded.append(yaml.safe_load(Path(path).read_text())["rules"])
            return 0

        with patch.object(control_plane.reload, "reload", side_effect=reload), \
                patch.object(self.panel, "_verify_live", side_effect=RuntimeError("verification failed")):
            with self.assertRaisesRegex(RuntimeError, "verification failed"):
                self.panel._publish(candidate, None, updated, self.panel.state, live=True)
        self.assertEqual(loaded, [updated["rules"], previous["rules"]])
        self.assertEqual(self.config(), previous)

    def test_failed_refresh_does_not_promote_the_rejected_source_snapshots(self):
        self.migrate()
        cached_official = self.panel.official_path.read_bytes()
        previous = control_plane.managed_store.source_cache(
            self.panel.cache, self.panel.state["published"]["subscriptions"][0]["sources"][0],
        )
        previous.write_bytes(self.saved_subscription.read_bytes())
        cached_subscription = previous.read_bytes()

        def download(entry, path, **options):
            document = {"proxies": [self.first, self.backup, proxy("new", 1083)]}
            path.write_text(yaml.safe_dump(document))
            return document

        with patch.object(control_plane.subscriptions, "download", side_effect=download), \
                patch.object(control_plane.managed_rules, "fetch_official", return_value={**self.official, "revision": "b" * 40}), \
                patch.object(control_plane.reload, "reload", return_value=0), \
                patch.object(self.panel, "_verify_live", side_effect=RuntimeError("candidate failed")):
            with self.assertRaisesRegex(RuntimeError, "candidate failed"):
                self.panel.activate("fake-binary")
        self.assertEqual(self.panel.official_path.read_bytes(), cached_official)
        self.assertEqual(previous.read_bytes(), cached_subscription)

    def test_restart_recovers_an_interruption_between_the_two_artifacts(self):
        active = self.migrate()
        before = (self.main_path.read_bytes(), self.probe_path.read_bytes(), self.panel.state_path.read_bytes())
        updated = {**self.config(), "rules": ["DOMAIN,staged.example,DIRECT", "MATCH,出口"]}
        candidate = self.root / "staged.yaml"
        candidate.write_text(yaml.safe_dump(updated, allow_unicode=True))
        copy = control_plane.atomic_copy

        def interrupted_copy(source, destination):
            if destination == self.probe_path:
                raise SystemExit("interrupted before recording the probe artifact")
            return copy(source, destination)

        with patch.object(control_plane, "atomic_copy", side_effect=interrupted_copy):
            with self.assertRaises(SystemExit):
                self.panel._publish(candidate, candidate, updated, self.panel.state, live=False)
        self.assertTrue(self.panel.journal.exists())
        self.assertEqual(self.config(), updated)
        recovered = self.open_panel()
        self.assertFalse(recovered.journal.exists())
        self.assertEqual((self.main_path.read_bytes(), self.probe_path.read_bytes(), self.panel.state_path.read_bytes()), before)
        self.assertEqual(recovered.state["activeId"], active.id)

    def test_missing_refresh_cache_does_not_replace_the_installed_pool(self):
        active = self.migrate()
        before = (self.main_path.read_bytes(), self.probe_path.read_bytes(), self.panel.state_path.read_bytes())
        self.saved_subscription.unlink()
        with self.assertRaisesRegex(RuntimeError, "no usable cached nodes"):
            self.panel.activate("fake-binary")
        self.assertEqual(self.panel.state["activeId"], active.id)
        self.assertEqual(len(self.panel.pool()), 2)
        self.assertEqual((self.main_path.read_bytes(), self.probe_path.read_bytes(), self.panel.state_path.read_bytes()), before)


if __name__ == "__main__":
    unittest.main()

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import yaml

from panel import jobs, managed_nodes as nodes, score


def proxy(name, server="127.0.0.1", port=1080):
    return {"name": name, "type": "socks5", "server": server, "port": port}


class PoolTests(unittest.TestCase):
    def test_source_reordering_changes_only_display_names(self):
        first = ("first", [proxy("shared")])
        second = ("second", [proxy("shared", port=1081)])
        pool = nodes.build_pool([first, second])
        reordered = nodes.build_pool([second, first])
        self.assertEqual([node.name for node in pool], ["shared", "[second] shared"])
        self.assertEqual([node.name for node in reordered], ["shared", "[first] shared"])
        self.assertEqual(pool[0].id, reordered[1].id)
        self.assertEqual(pool[0].revision, reordered[1].revision)
        self.assertNotEqual(pool[0].id, pool[1].id)

    def test_duplicate_source_names_survive_reordering_without_swapping_nodes(self):
        entries = [proxy("duplicate"), proxy("duplicate", port=1081), proxy("duplicate", port=1081)]
        first = nodes.build_pool([("source", entries)])
        second = nodes.build_pool([("source", reversed(entries))])
        self.assertEqual(len({node.id for node in first}), 3)
        self.assertEqual({node.id: node.revision for node in first},
                         {node.id: node.revision for node in second})

    def test_configuration_change_invalidates_health_without_changing_unique_id(self):
        old = nodes.Node("source", "node", proxy("node"))
        new = nodes.Node("source", "node", proxy("node", port=1081))
        self.assertEqual(old.id, new.id)
        self.assertNotEqual(old.revision, new.revision)
        self.assertEqual(nodes.Node.from_dict(json.loads(json.dumps(new.to_dict()))), new)

    def test_legacy_name_migrates_once_without_falling_through_a_missing_id(self):
        node, = nodes.build_pool([("source", [proxy("node")])])
        self.assertEqual(nodes.find_node([node], legacy_name="node"), node)
        self.assertEqual(nodes.find_node([node], node.id), node)
        self.assertIsNone(nodes.find_node([node], "different-id", legacy_name="node"))
        duplicate_display = nodes.Node("other", "node", proxy("node"))
        self.assertIsNone(nodes.find_node([node, duplicate_display], legacy_name="node"))


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.pool = nodes.build_pool([("source", [proxy("active"), proxy("first"), proxy("second")])])
        self.active, self.first, self.second = self.pool
        self.health = nodes.NodeHealth()

    def choose(self, *, auto=True, now=900, scores=None):
        return self.health.choose(self.pool, self.active.id, auto, now=now, scores=scores)

    def test_three_hard_failures_switch_even_in_manual_mode(self):
        for now in (300, 600):
            self.health.observe(self.active, None, now=now)
            self.health.observe(self.first, 100, now=now)
        self.assertIsNone(self.choose(auto=False, now=600))
        self.health.observe(self.active, None, now=900)
        self.assertIsNone(self.choose(auto=False))
        self.health.observe(self.first, 100, now=900)
        self.health.observe(self.second, 135, now=900)
        decision = self.choose(auto=False, scores={self.first.id: 40, self.second.id: 76})
        self.assertEqual(decision, nodes.Decision(self.second, "hard-failure"))

    def test_three_successive_paired_slow_rounds_switch_only_in_automatic_mode(self):
        for now in (300, 600, 900):
            self.health.observe(self.active, 1000, now=now)
            self.health.observe(self.first, 330, now=now)
        # A fast but unconfirmed alternative cannot win on score alone.
        self.health.observe(self.second, 70, now=900)
        scores = {self.first.id: 30, self.second.id: 90}
        self.assertIsNone(self.choose(auto=False, scores=scores))
        self.assertEqual(self.choose(scores=scores), nodes.Decision(self.first, "sustained-degradation"))

    def test_slow_sample_must_exceed_both_the_ratio_and_absolute_margin(self):
        for delays in ((350, 100), (800, 440), (600, 300)):
            with self.subTest(delays=delays):
                self.health = nodes.NodeHealth()
                for now in (300, 600, 900):
                    self.health.observe(self.active, delays[0], now=now)
                    self.health.observe(self.first, delays[1], now=now)
                self.assertIsNone(self.choose())

    def test_unknown_infrastructure_sample_breaks_hard_failure_streak(self):
        self.health.observe(self.active, None, now=300)
        self.health.observe(self.active, None, now=600, probe_available=False)
        self.health.observe(self.active, None, now=900)
        self.health.observe(self.first, 150, now=900)
        self.assertIsNone(self.choose())

    def test_old_or_duplicate_rounds_do_not_supply_missing_evidence(self):
        for now in (300, 300, 600, 1200):
            self.health.observe(self.active, None, now=now)
        self.health.observe(self.first, 120, now=1200)
        self.assertIsNone(self.choose(now=1200))

    def test_health_history_follows_the_configured_probe_interval(self):
        self.health = nodes.NodeHealth(interval_seconds=600)
        for now in (600, 1200, 1800):
            self.health.observe(self.active, None, now=now)
            self.health.observe(self.first, 120, now=now)
        self.assertEqual(self.choose(now=1800), nodes.Decision(self.first, "hard-failure"))

        self.health.interval_seconds = 30
        restored = nodes.NodeHealth.from_dict(self.health.to_dict(), interval_seconds=30)
        for history in (self.health, restored):
            self.health = history
            self.health.observe(self.active, None, now=1830)
            self.health.observe(self.first, 120, now=1830)
            self.assertIsNone(self.choose(now=1830))
            self.health.observe(self.active, None, now=1860)
            self.health.observe(self.first, 120, now=1860)
            self.assertEqual(self.choose(now=1860), nodes.Decision(self.first, "hard-failure"))

    def test_stale_or_replaced_alternatives_cannot_be_selected(self):
        for now in (300, 600, 900):
            self.health.observe(self.active, None, now=now)
        self.health.observe(self.first, 150, now=600)
        self.health.observe(self.second, 150, now=900)
        updated = nodes.Node(self.second.origin, self.second.original_name, proxy("second", port=9999))
        self.pool = (self.active, self.first, updated)
        self.assertIsNone(self.choose())
        self.assertIsNone(self.choose(now=1500))

    def test_unknown_or_removed_active_node_does_not_force_failover(self):
        self.health.observe(self.first, 100, now=900)
        self.assertIsNone(self.choose())
        self.assertIsNone(self.health.choose([self.first], self.active.id, True, now=900))
        self.assertEqual(self.health.choose([self.first], None, False, now=900),
                         nodes.Decision(self.first, "no-active-node"))

    def test_recovered_higher_score_does_not_preempt_a_healthy_active_node(self):
        for now in (300, 600, 900):
            self.health.observe(self.active, 150, now=now)
            self.health.observe(self.first, 120, now=now)
        self.assertIsNone(self.choose(scores={self.active.id: 10, self.first.id: 90}))

    def test_health_round_trips_without_credentials_and_corrupt_records_are_ignored(self):
        for now in (300, 600, 900):
            self.health.observe(self.active, None, now=now)
        self.health.observe(self.first, 130, now=900)
        raw = json.loads(json.dumps(self.health.to_dict(pool=self.pool)))
        raw[self.second.id] = {"revision": self.second.revision, "samples": [{"bad": True}]}
        self.health = nodes.NodeHealth.from_dict(raw)
        self.assertIsNone(self.health.latest(self.second, now=900))
        self.assertEqual(self.choose(), nodes.Decision(self.first, "hard-failure"))
        self.assertEqual(set(self.health.to_dict(pool=[self.first])), {self.first.id})


class ProbeTests(unittest.TestCase):
    def test_probe_requires_expected_status_and_confirms_url_health(self):
        healthy = {"extra": {nodes.HEALTH_URL: {"alive": True}}}
        wrong_status = {"extra": {nodes.HEALTH_URL: {"alive": False}}}
        with patch.object(nodes, "controller", side_effect=[{"delay": 123}, healthy,
                                                           {"delay": 90}, wrong_status]) as controller:
            self.assertEqual(nodes.probe_node("sample/name", "http://localhost", secret="test"), 123)
            self.assertIsNone(nodes.probe_node("sample/name", "http://localhost", secret="test"))
        route = urlsplit(controller.call_args_list[0].args[0])
        self.assertEqual(route.path, "/proxies/sample%2Fname/delay")
        self.assertEqual(parse_qs(route.query), {"url": [nodes.HEALTH_URL], "expected": ["204"],
                                                "timeout": ["3000"]})

    def test_only_a_confirmed_node_probe_failure_counts_as_hard_failure(self):
        for code in (503, 504):
            failure = HTTPError("http://localhost", code, "failure", {}, io.BytesIO())
            with patch.object(nodes, "controller", side_effect=failure):
                self.assertIsNone(nodes.probe_node("node", "http://localhost", secret="test"))
        for failure in (OSError("missing controller"), HTTPError("http://localhost", 400, "bad", {}, io.BytesIO())):
            with patch.object(nodes, "controller", side_effect=failure):
                with self.assertRaises(nodes.ProbeUnavailable):
                    nodes.probe_node("node", "http://localhost", secret="test")


class ManagedJobsTests(unittest.TestCase):
    def test_scoring_reads_the_full_probe_pool_and_keeps_the_main_secret(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            main, probe = root / "main.yaml", root / "probe.yaml"
            main.write_text(yaml.safe_dump({"secret": "main", "proxies": [proxy("active")]}))
            candidates = [proxy("active"), proxy("standby", port=1081)]
            probe.write_text(yaml.safe_dump({"secret": "probe", "proxies": candidates}))
            with (
                patch.dict(os.environ, {"PANEL_MANAGED_SINGLE_NODE": "1"}),
                patch.object(score, "CONFIG", main),
                patch.object(score.runtime, "PROBE_CONFIG", probe),
                patch.object(score, "_api") as api,
            ):
                self.assertEqual(score._secret(), "main")
                self.assertEqual(score.nodes("main"), ["active", "standby"])
                self.assertEqual(score._scoring_proxies(), candidates)
                api.assert_not_called()
                os.environ["PANEL_MANAGED_SINGLE_NODE"] = "0"
                self.assertEqual(score._scoring_proxies(), [proxy("active")])

    def test_staged_probe_uses_the_requested_binary_without_opening_node_listeners(self):
        candidates = [proxy("active"), proxy("standby", port=1081)]
        process = Mock()
        process.poll.return_value = None

        def command(binary, home, path):
            self.assertEqual(binary, "candidate-binary")
            document = yaml.safe_load(path.read_text())
            self.assertEqual(document["proxies"], candidates)
            self.assertEqual(document["listeners"], [])
            return [str(binary)]

        with (
            patch.object(score.runtime, "kernel", side_effect=command) as kernel,
            patch.object(score.subprocess, "Popen", return_value=process),
            patch.object(score.runtime, "terminate") as terminate,
            patch.object(score, "_api", return_value={"version": "fixture"}),
            patch.object(score.socket, "create_connection") as node_listener,
        ):
            with score.scoring_kernel(["active", "standby"], "fixture", proxies=candidates,
                                      binary="candidate-binary", listeners_enabled=False) as (controller, listeners):
                self.assertTrue(controller.startswith("http://127.0.0.1:"))
                self.assertEqual(listeners, {})
            kernel.assert_called_once()
            node_listener.assert_not_called()
            terminate.assert_called_once_with(process, timeout=3)

    def test_managed_validation_checks_inline_counts_and_nested_rule_references(self):
        providers = {
            "ip": {"type": "inline", "behavior": "ipcidr", "payload": ["192.0.2.0/24", "198.51.100.0/24"]},
            "extra": {"type": "inline", "behavior": "domain", "payload": ["test.example"]},
        }
        config = {"proxies": [proxy("active")], "secret": "main", "rule-providers": providers,
                  "proxy-groups": [{"name": jobs.merge.EXIT_GROUP, "type": "select", "proxies": ["active"]}],
                  "rules": ["AND,((NETWORK,UDP),(RULE-SET,ip,no-resolve)),REJECT", "MATCH,出口"]}
        loaded = {"ip": {"vehicleType": "Inline", "ruleCount": 2},
                  "extra": {"vehicleType": "Inline", "ruleCount": 1}}
        self.assertEqual(jobs.rules.required_rules(config), {"ip"})
        with (
            patch.dict(os.environ, {"PANEL_MANAGED_SINGLE_NODE": "1"}),
            patch.object(jobs, "check") as check,
            patch.object(jobs.rules, "read_config", return_value=config),
            patch.object(jobs.rules, "validate_bundle") as validate_bundle,
            patch.object(jobs, "controller", return_value={"providers": loaded}) as controller,
            patch.object(jobs.validate, "validate_tree") as legacy_validate,
        ):
            jobs.preflight()
            check.assert_has_calls([call(jobs.CONFIG, jobs.CACHE), call(jobs.PROBE_CONFIG, jobs.PROBE_DIR)])
            validate_bundle.assert_called_once_with(jobs.CACHE, providers, {"ip", "extra"})
            controller.assert_not_called()
            jobs.validate_configs(check_live=True)
            controller.assert_called_once_with("/providers/rules", jobs.API, secret="main")
            legacy_validate.assert_not_called()
            loaded["ip"]["ruleCount"] = 1
            with self.assertRaisesRegex(RuntimeError, "differ.*ip"):
                jobs.validate_configs(check_live=True)

    def test_old_fallback_keeps_legacy_validation_during_migration(self):
        old = {"proxy-groups": [{"name": jobs.merge.EXIT_GROUP, "type": "fallback"}], "secret": "old"}
        with (
            patch.dict(os.environ, {"PANEL_MANAGED_SINGLE_NODE": "1"}),
            patch.object(jobs, "check"),
            patch.object(jobs.rules, "read_config", return_value=old),
            patch.object(jobs.rules, "validate_bundle"),
            patch.object(jobs.rules, "live", return_value=[]) as live,
            patch.object(jobs.validate, "validate_tree", return_value=0) as legacy_validate,
        ):
            jobs.validate_configs(check_live=True)
        live.assert_called_once_with(jobs.API, "old", set())
        legacy_validate.assert_called_once_with(str(jobs.DATA))


if __name__ == "__main__":
    unittest.main()

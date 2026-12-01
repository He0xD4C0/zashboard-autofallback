"""合并模块的纯函数测试：评分快照的容错、组排序。

merge.py 在 import 时会读环境变量（secret、站点组、路径），所以每个用例
用独立的模块加载，避免互相污染。
"""

import importlib.util
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

import yaml

from tools.rules import required_rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "panel", "merge.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScoreTableTests(unittest.TestCase):
    def test_malformed_entry_is_skipped(self):
        merge = load("merge_bad")
        merge.SCORES = os.path.join(ROOT, "tests", "fixtures", "scores.malformed.json")
        err = io.StringIO()
        with (
            patch.object(merge.time, "time", return_value=os.path.getmtime(merge.SCORES)),
            redirect_stderr(err),
        ):
            table = merge._score_table()
        self.assertIn("good", table)
        self.assertNotIn("broken", table)
        self.assertIn("ignoring malformed score entry", err.getvalue())

    def test_rank_orders_by_score_then_keeps_unscored_last(self):
        merge = load("merge_rank")
        scores = {"a": (10.0, {"gstatic": 10.0}), "b": (99.0, {"gstatic": 99.0})}
        self.assertEqual(merge._rank(["a", "x", "b"], scores), ["b", "a", "x"])


class SiteGroupTests(unittest.TestCase):
    def test_absent_without_env(self):
        os.environ.pop("MIHOMO_SITE_DOMAINS", None)
        os.environ.pop("MIHOMO_SITE_HEALTH_URL", None)
        merge = load("merge_no_site")
        self.assertFalse(merge.SITE_ENABLED)
        self.assertEqual(merge.SITE_RULES, [])

    def test_present_with_env(self):
        os.environ["MIHOMO_SITE_DOMAINS"] = "panel.example.com"
        os.environ["MIHOMO_SITE_HEALTH_URL"] = "https://panel.example.com/"
        try:
            merge = load("merge_site")
            self.assertTrue(merge.SITE_ENABLED)
            self.assertEqual(
                merge.SITE_RULES, ["DOMAIN-SUFFIX,panel.example.com,出口"]
            )
        finally:
            os.environ.pop("MIHOMO_SITE_DOMAINS", None)
            os.environ.pop("MIHOMO_SITE_HEALTH_URL", None)

    def test_partial_config_is_rejected(self):
        os.environ["MIHOMO_SITE_DOMAINS"] = "panel.example.com"
        os.environ.pop("MIHOMO_SITE_HEALTH_URL", None)
        try:
            with self.assertRaises(SystemExit):
                load("merge_partial")
        finally:
            os.environ.pop("MIHOMO_SITE_DOMAINS", None)


class StartupPolicyTests(unittest.TestCase):
    def test_refresh_and_restore_use_startup_policy_with_dynamic_nodes_and_rules(self):
        merge = load("merge_startup_policy")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, config, rule_file = [root / name for name in ("pool.yaml", "config.yaml", "rules.yaml")]
            rule_file.write_text("rules: ['DOMAIN,curated.test,DIRECT']")
            source.write_text(yaml.safe_dump({
                "mode": "global", "log-level": "silent", "tcp-concurrent": False,
                "dns": {"enable": False}, "tun": {"enable": True},
                "external-controller": "0.0.0.0:9090", "hosts": {"example.test": "127.0.0.1"},
                "proxies": [{"name": "test-node", "type": "http", "server": "127.0.0.1", "port": 9}],
                "rules": ["DOMAIN,subscription.test,DIRECT"],
            }))
            with (
                patch.dict(os.environ, {"DATA_DIR": str(root / "data")}),
                patch.multiple(merge, RULESET=str(rule_file), SUB_RULES=True, API_SECRET="test",
                               LOCAL_NODES="", SCORES=str(root / "scores.json")),
            ):
                merge.main(str(config), [str(source)])
                generated = yaml.safe_load(config.read_text())
                template = root / "data" / "panel" / "mihomo-base.yaml"
                self.assertEqual(template.read_bytes(), merge.DEFAULT_STARTUP_TEMPLATE.read_bytes())
                startup = yaml.safe_load(template.read_text())
                self.assertEqual({key: generated[key] for key in startup}, startup)
                self.assertNotIn("proxies", startup)
                self.assertNotIn("secret", startup)
                self.assertEqual(generated["mode"], "rule")
                self.assertEqual(generated["external-controller"], merge.API_LISTEN)
                self.assertNotIn("tun", generated)
                self.assertNotIn("hosts", generated)
                self.assertIn("DOMAIN,subscription.test,DIRECT", generated["rules"])

                edited = yaml.safe_dump({**startup, "log-level": "debug"})
                template.write_text(edited)
                merge.main(str(config), [str(source)])
                generated["log-level"] = "debug"
                self.assertEqual(yaml.safe_load(config.read_text()), generated)

                legacy = yaml.safe_load(config.read_text())
                legacy.update({"mode": "direct", "external-ui": "legacy"})
                legacy["proxy-groups"][0]["interval"] = 1
                config.write_text(yaml.safe_dump(legacy))
                source.unlink()
                merge.restore(config)

            self.assertEqual(yaml.safe_load(config.read_text()), generated)
            self.assertEqual(template.read_text(), edited)

    def test_existing_startup_template_survives_new_image_default(self):
        merge = load("merge_startup_seed")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = merge.seed_startup_template(root / "data")
            initial = path.read_bytes()
            new_default = root / "mihomo-base.yaml"
            new_default.write_text("log-level: warning\n")
            with patch.object(merge, "DEFAULT_STARTUP_TEMPLATE", new_default):
                self.assertEqual(merge.seed_startup_template(root / "data"), path)
            self.assertEqual(path.read_bytes(), initial)


class RulesetTests(unittest.TestCase):
    def setUp(self):
        os.environ["MIHOMO_RULESET"] = os.path.join(
            ROOT, "tests", "fixtures", "ruleset.tiny.yaml"
        )
        self.merge = load("merge_ruleset")

    def tearDown(self):
        os.environ.pop("MIHOMO_RULESET", None)

    def test_targets_are_mapped_to_local_groups(self):
        self.assertEqual(self.merge._map_rule("RULE-SET,Ads,REJECT"), "RULE-SET,Ads,REJECT")
        self.assertEqual(self.merge._map_rule("RULE-SET,CN,国内流量"), "RULE-SET,CN,DIRECT")
        self.assertEqual(self.merge._map_rule("RULE-SET,AI,人工智能"), "RULE-SET,AI,出口")
        self.assertEqual(
            self.merge._map_rule("DOMAIN-SUFFIX,example.com,国外流量"),
            "DOMAIN-SUFFIX,example.com,出口",
        )

    def test_and_rule_maps_last_segment(self):
        self.assertEqual(
            self.merge._map_rule("AND,((DST-PORT,443),(NETWORK,UDP)),REJECT"),
            "AND,((DST-PORT,443),(NETWORK,UDP)),REJECT",
        )

    def test_no_resolve_suffix_survives(self):
        self.assertEqual(
            self.merge._map_rule("RULE-SET,ProxyIP,国外流量,no-resolve"),
            "RULE-SET,ProxyIP,出口,no-resolve",
        )

    def test_ruleset_loads_providers_and_drops_match(self):
        providers, rules, fixed = self.merge._load_ruleset()
        self.assertEqual(sorted(providers), ["AI", "Ads", "CN"])
        self.assertEqual(len(rules), 5)
        self.assertEqual(len(self.merge._map_rules(rules)), 5)
        self.assertEqual(fixed, self.merge.PINNED_RULES)

    def test_default_game_rules_allow_direct_before_udp_443_reject(self):
        config = {}
        self.merge.apply_rules(config, [], Path(ROOT) / "rules/henrychiao.yaml")
        rules = config["rules"]
        games = rules.index("RULE-SET,Games,DIRECT")
        game_udp = rules.index(
            "AND,((NETWORK,UDP),(DST-PORT,16172/3478-3480/20000-30000),"
            "(OR,((IP-CIDR,185.106.204.0/22,no-resolve),(IP-CIDR,78.138.44.0/24,no-resolve),"
            "(IP-CIDR,91.225.125.0/24,no-resolve),(IP-CIDR,89.149.224.35/32,no-resolve)))),DIRECT"
        )
        hosted_udp = rules.index(
            "AND,((NETWORK,UDP),(DST-PORT,20017),(IP-CIDR,50.115.13.72/32,no-resolve)),DIRECT"
        )
        udp_443_reject = rules.index("AND,((DST-PORT,443),(NETWORK,UDP)),REJECT")
        self.assertLess(rules.index("DOMAIN-SUFFIX,steampowered.com,出口"), games)
        self.assertLess(rules.index("RULE-SET,Advertising,REJECT"), min(games, game_udp, hosted_udp))
        self.assertLess(max(games, game_udp, hosted_udp), udp_443_reject)
        self.assertNotIn("NETWORK,UDP,DIRECT", map(str.upper, rules))
        self.assertEqual(rules[-1], "MATCH,出口")

    def merge_subscription(self, enabled):
        source = yaml.safe_load((Path(ROOT) / "tests/fixtures/dev-subscription.yaml").read_text())
        source["rules"] = [
            "AND,((RULE-SET,Ads),(NETWORK,tcp)),DIRECT",
            "RULE-SET,subscription-Ads,REJECT",
            "SUB-RULE,(NETWORK,tcp),custom",
        ]
        source["sub-rules"] = {"custom": ["RULE-SET,Ads,old-group", "MATCH,DIRECT"]}
        source["rule-providers"] = {
            "Ads": {"type": "http", "behavior": "domain", "url": "https://example.com/sub.yml",
                    "path": "../../legacy-path"},
            "subscription-Ads": {"type": "inline", "behavior": "domain", "payload": ["sub.example"]},
            "unused": {"type": "inline", "behavior": "domain", "payload": ["unused.example"]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            src, dst = path / "sub.yaml", path / "config.yaml"
            src.write_text(yaml.safe_dump(source))
            with patch.multiple(self.merge, SUB_RULES=enabled, API_SECRET="test", SCORES=str(path / "scores.json")):
                self.merge.main(str(dst), [str(src)])
            return yaml.safe_load(dst.read_text())

    def test_subscription_rule_providers_survive_merge_with_name_collisions(self):
        config = self.merge_subscription(enabled=True)
        providers = config["rule-providers"]
        self.assertEqual(providers["Ads"]["url"], "https://example.com/ads.mrs")
        self.assertEqual(providers["subscription-Ads-2"]["url"], "https://example.com/sub.yml")
        self.assertEqual(providers["subscription-Ads-2"]["path"],
                         "./rule-providers/subscription/subscription-Ads-2.mrs")
        self.assertEqual(providers["subscription-Ads"]["payload"], ["sub.example"])
        self.assertNotIn("unused", providers)
        self.assertIn("RULE-SET,Ads,REJECT", config["rules"])
        self.assertIn("AND,((RULE-SET,subscription-Ads-2),(NETWORK,tcp)),DIRECT", config["rules"])
        self.assertIn("SUB-RULE,(NETWORK,tcp),custom", config["rules"])
        self.assertEqual(config["sub-rules"]["custom"],
                         ["RULE-SET,subscription-Ads-2,出口", "MATCH,DIRECT"])
        self.assertEqual(required_rules(config), providers.keys())

    def test_default_merge_drops_subscription_providers_and_sub_rules(self):
        config = self.merge_subscription(enabled=False)
        self.assertEqual(set(config["rule-providers"]), {"AI", "Ads", "CN"})
        self.assertNotIn("sub-rules", config)
        self.assertNotIn("RULE-SET,subscription-Ads,REJECT", config["rules"])


if __name__ == "__main__":
    unittest.main()

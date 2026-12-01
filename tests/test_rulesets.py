"""Checks for HTTPS ruleset sources and durable replacement."""

import hashlib
import json
import socket
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import yaml

from panel import merge, rulesets


class RuleSourceTests(unittest.TestCase):
    def test_private_addresses_are_rejected_before_download(self):
        answer = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        with patch.object(rulesets.socket, "getaddrinfo", return_value=answer), \
             patch.object(rulesets.subprocess, "run") as curl:
            with self.assertRaisesRegex(ValueError, "public addresses"):
                rulesets.get("https://rules.example", Path("/unused"), 1024)
        curl.assert_not_called()

    def test_rejects_credentialed_non_https_and_nonstandard_ports(self):
        for address in ("http://example.com/rules", "file:///data/config.yaml",
                        "https://user:pass@example.com", "https://example.com:8080/rules"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                rulesets.https_source(address)

    def test_public_github_fallback_preserves_explicit_branch(self):
        with patch.object(rulesets, "fetch", side_effect=[OSError(), RuntimeError(), None]) as fetch:
            rulesets.get("https://raw.githubusercontent.com/owner/repo/refs/heads/main/rules.yaml",
                         Path("/unused"), 1024)
        self.assertEqual(fetch.call_args_list[1].args[0],
                         "https://api.github.com/repos/owner/repo/contents/rules.yaml?ref=main")
        self.assertEqual(fetch.call_args_list[2].args[0],
                         "https://cdn.jsdelivr.net/gh/owner/repo@main/rules.yaml")

    def test_manifest_drops_unmanaged_fields(self):
        doc = {
            "rules": ["RULE-SET,example,DIRECT"], "external-controller": "0.0.0.0:9090",
            "rule-providers": {"example": {
                "type": "http", "behavior": "domain", "format": "text",
                "url": "https://example.com/domains", "path": "/data/secrets/node",
            }},
        }
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "download"
            source.write_text(yaml.safe_dump(doc))
            parsed = rulesets.sanitize_document(source, "https://example.com/rules")
        self.assertNotIn("external-controller", parsed)
        self.assertNotIn("path", parsed["rule-providers"]["example"])

    def test_local_rules_reject_unmanaged_targets_and_catchalls(self):
        for rule in (
            "DOMAIN,example.com,OtherExit",
            "AND,((NETWORK,UDP),(DST-PORT,443)),OtherExit",
            "MATCH,出口",
            "FINAL,DIRECT",
        ):
            with self.subTest(rule=rule), self.assertRaisesRegex(ValueError, "local rule on line 1"):
                rulesets.validate_local_rules([rule])

    def test_legacy_targets_converge_to_single_exit(self):
        config = {
            "proxies": [{"name": "node"}],
            "proxy-groups": [
                {"name": "出口", "type": "fallback", "url": merge.HEALTH_URL, "proxies": ["node"]},
                {"name": "AI出口", "type": "fallback", "proxies": ["node"]},
                {"name": "legacy", "type": "select", "proxies": ["node"]},
            ],
            "rules": [
                *(rule.replace(",出口", ",AI出口") if rule in merge.AI_RULES else rule
                  for rule in merge.PINNED_RULES),
                "DOMAIN,example.com,legacy", "MATCH,出口",
            ],
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.yaml"
            path.write_text(rulesets.encode(config))
            with patch.object(merge, "API_SECRET", "fixture"):
                merge.restore(path)
            restored = yaml.safe_load(path.read_text())
        self.assertEqual([group["name"] for group in restored["proxy-groups"]], ["出口"])
        self.assertIn("DOMAIN,example.com,出口", restored["rules"])


class RuleTransactionTests(unittest.TestCase):
    def test_rule_update_keeps_subscription_provider_out_of_curated_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            active, config, cache = [root / name for name in ("active", "config", "cache")]
            scratch = root / "scratch"
            scratch.mkdir()
            active.write_text(rulesets.encode({"rules": ["DOMAIN,old.example,DIRECT"]}))
            subscription = {
                "type": "file", "behavior": "domain", "format": "text",
                "path": "rule-providers/subscription-assets/Ads",
            }
            config.write_text(rulesets.encode({
                "rules": [*merge.PINNED_RULES, "DOMAIN,old.example,DIRECT", "RULE-SET,Ads,DIRECT", "MATCH,出口"],
                "rule-providers": {"Ads": subscription},
            }))
            manifest_url = "https://example.com/rules.yaml"
            provider_url = "https://example.com/ads.list"

            def download(url, path, _limit):
                if url == manifest_url:
                    path.write_text(rulesets.encode({
                        "rules": ["RULE-SET,Ads,REJECT"],
                        "rule-providers": {"Ads": {
                            "type": "http", "behavior": "domain", "format": "text", "url": provider_url,
                        }},
                    }))
                else:
                    self.assertEqual(url, provider_url)
                    path.write_text("curated.example\n")

            with (
                patch.multiple(rulesets, ACTIVE=active, CONFIG=config, CACHE=cache, get=download),
                patch.object(merge, "SUB_RULES", True),
                patch.object(rulesets.rules, "validate_bundle"),
            ):
                candidate, manifest = rulesets.stage_update(scratch, manifest_url)
            installed = yaml.safe_load(candidate.read_text())
            self.assertIn("RULE-SET,Ads,REJECT", installed["rules"])
            self.assertIn("RULE-SET,subscription-Ads,DIRECT", installed["rules"])
            self.assertEqual(installed["rule-providers"]["subscription-Ads"], subscription)
            self.assertEqual(set(yaml.safe_load(manifest)["pinned-providers"]), {"Ads"})

    def test_save_and_clear_local_rules_keeps_upstream_and_subscription_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            active = root / "active.yaml"
            config = root / "config.yaml"
            journal = root / ".update.json"
            scratch = root / "scratch"
            scratch.mkdir()
            upstream = "DOMAIN,overlap.example,出口"
            subscription = "DOMAIN,subscription.example,DIRECT"
            local = "DOMAIN,overlap.example,DIRECT"
            active.write_text(rulesets.encode({
                "source": "https://example.com/rules.yaml",
                "rules": [upstream],
            }))
            config.write_text(rulesets.encode({
                "rules": [*merge.PINNED_RULES, upstream, subscription, "MATCH,出口"],
            }))

            with (
                patch.multiple(rulesets, ACTIVE=active, CONFIG=config, JOURNAL=journal, RUNTIME=root, CACHE=root),
                patch.object(merge, "SUB_RULES", True),
                patch.object(rulesets.rules, "validate_bundle"),
                patch.object(rulesets.rules, "live", return_value=[]),
                patch.object(rulesets.reload, "reload", return_value=0),
            ):
                candidate, manifest = rulesets.stage_local_update(scratch, ["DOMAIN, overlap.example,DIRECT"])
                rulesets.commit(candidate, manifest, "fixture")
                self.assertEqual(yaml.safe_load(config.read_text())["rules"], [
                    *merge.PINNED_RULES, local, upstream, subscription, "MATCH,出口",
                ])
                self.assertEqual(yaml.safe_load(active.read_text())["local-rules"], [local])

                candidate, manifest = rulesets.stage_local_update(scratch, [])
                rulesets.commit(candidate, manifest, "fixture")

            self.assertEqual(yaml.safe_load(config.read_text())["rules"], [
                *merge.PINNED_RULES, upstream, subscription, "MATCH,出口",
            ])
            saved = yaml.safe_load(active.read_text())
            self.assertEqual(saved.get("local-rules", []), [])
            self.assertEqual(saved["source"], "https://example.com/rules.yaml")
            self.assertEqual(saved["rules"], [upstream])

    def test_rule_source_update_keeps_local_rules_and_provider_dependencies(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            active = root / "active.yaml"
            config = root / "config.yaml"
            cache = root / "cache"
            scratch = root / "scratch"
            scratch.mkdir()
            local_provider = {
                "type": "file", "behavior": "domain", "format": "text",
                "path": "rule-providers/local/Local",
            }
            local_file = cache / local_provider["path"]
            local_file.parent.mkdir(parents=True)
            local_file.write_text("local.example\n")
            local = "RULE-SET,Local,DIRECT"
            retained_provider = {
                "type": "http", "behavior": "domain", "format": "text",
                "url": "https://example.com/retained.list",
            }
            retained = "RULE-SET,Retained,出口"
            old_upstream = "DOMAIN,old.example,DIRECT"
            new_upstream = "DOMAIN,new.example,出口"
            active.write_text(rulesets.encode({
                "rules": [old_upstream],
                "local-rules": [local, retained],
                "rule-providers": {"Local": local_provider, "Retained": retained_provider},
            }))
            config.write_text(rulesets.encode({
                "rules": [*merge.PINNED_RULES, local, retained, old_upstream, "MATCH,出口"],
                "rule-providers": {"Local": local_provider, "Retained": retained_provider},
            }))
            manifest_url = "https://example.com/rules.yaml"

            def download(url, path, _limit):
                if url == retained_provider["url"]:
                    path.write_text("retained.example\n")
                    return
                self.assertEqual(url, manifest_url)
                path.write_text(rulesets.encode({
                    "rules": [new_upstream],
                    "local-rules": ["DOMAIN,remote-local.example,REJECT"],
                }))

            with (
                patch.multiple(rulesets, ACTIVE=active, CONFIG=config, CACHE=cache, get=download),
                patch.object(rulesets.rules, "validate_bundle"),
            ):
                candidate, manifest = rulesets.stage_update(scratch, manifest_url)

            staged = yaml.safe_load(candidate.read_text())
            self.assertEqual(staged["rules"], [*merge.PINNED_RULES, local, retained, new_upstream, "MATCH,出口"])
            self.assertEqual(staged["rule-providers"]["Local"], local_provider)
            self.assertEqual(staged["rule-providers"]["Retained"]["type"], "file")
            saved = yaml.safe_load(manifest)
            self.assertEqual(saved["source"], manifest_url)
            self.assertEqual(saved["local-rules"], [local, retained])
            self.assertEqual(saved["rule-providers"]["Local"], local_provider)
            self.assertEqual(saved["rule-providers"]["Retained"], retained_provider)

    def test_rule_source_update_migrates_legacy_preset_prefix_after_restart(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            seed = root / "preset.yaml"
            active = root / "active.yaml"
            config = root / "config.yaml"
            scratch = root / "scratch"
            scratch.mkdir()
            local = "IP-CIDR,192.0.2.10/32,DIRECT,no-resolve"
            fixed = merge.PINNED_RULES[0]
            upstream = "DOMAIN,old.example,DIRECT"
            subscription = "DOMAIN,subscription.example,出口"
            seed.write_text(rulesets.encode({"rules": [fixed, upstream]}))
            active.write_text(rulesets.encode({"rules": [local, fixed, upstream]}))
            config.write_text(rulesets.encode({
                "proxies": [{"name": "node"}],
                "proxy-groups": [{"name": "出口", "proxies": ["node"]}],
                "rules": [*merge.PINNED_RULES, local, fixed, upstream, subscription, "MATCH,出口"],
            }))

            with patch.object(merge, "API_SECRET", "fixture"):
                merge.restore(config)
            self.assertEqual(yaml.safe_load(config.read_text())["rules"].count(fixed), 1)

            replacement = "DOMAIN,new.example,DIRECT"

            def download(_url, path, _limit):
                path.write_text(rulesets.encode({"rules": [replacement]}))

            with (
                patch.multiple(rulesets, SEED=seed, ACTIVE=active, CONFIG=config, CACHE=root, get=download),
                patch.object(merge, "SUB_RULES", True),
            ):
                candidate, manifest = rulesets.stage_update(scratch, "https://example.com/rules.yaml")

            self.assertEqual(yaml.safe_load(candidate.read_text())["rules"], [
                *merge.PINNED_RULES, local, replacement, subscription, "MATCH,出口",
            ])
            saved = yaml.safe_load(manifest)
            self.assertEqual(saved["local-rules"], [local])
            self.assertEqual(saved["rules"], [replacement])

    def test_official_rules_replace_legacy_rules_and_survive_restart(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            active = root / "active.yaml"
            config = root / "config.yaml"
            scratch = root / "scratch"
            scratch.mkdir()
            local = "IP-CIDR,192.0.2.10/32,DIRECT,no-resolve"
            active.write_text(rulesets.encode({
                "rules": ["RULE-SET,Ads,REJECT", "MATCH,出口"],
                "local-rules": [local],
                "rule-providers": {"Ads": {
                    "type": "file", "behavior": "domain", "format": "text",
                    "path": "rule-providers/ads.list",
                }},
            }))
            previous = {"proxies": [{"name": "node"}], "proxy-groups": [merge.exit_group(["node"])]}
            merge.apply_rules(previous, [], active)
            config.write_text(rulesets.encode(previous))
            self.assertEqual(previous["rules"][:len(merge.PINNED_RULES)], merge.PINNED_RULES)

            official = yaml.safe_load(rulesets.SEED.read_text())
            expected = [local, *official["rules"]]
            with (
                patch.multiple(rulesets, ACTIVE=active, CONFIG=config, JOURNAL=root / ".update.json",
                               RUNTIME=root, CACHE=root),
                patch.object(rulesets.reload, "reload", return_value=0),
                patch.object(rulesets.rules, "live", return_value=[]),
                patch.object(merge, "API_SECRET", "fixture"),
            ):
                candidate, manifest = rulesets.stage_official_update(scratch)
                rulesets.commit(candidate, manifest, "fixture")
                installed = yaml.safe_load(config.read_text())
                self.assertEqual(installed["rules"], expected)
                self.assertNotIn("rule-providers", installed)
                merge.restore(config, active)

            saved = yaml.safe_load(active.read_text())
            self.assertEqual(saved["local-rules"], [local])
            self.assertIs(saved["prepend-project-rules"], False)
            restored = yaml.safe_load(config.read_text())
            self.assertEqual(restored["rules"], expected)
            self.assertNotIn("rule-providers", restored)
            self.assertEqual(merge.installed_subscription_rules(restored, active), [])

    def test_failed_readiness_restores_previous_config_and_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            active, config, journal, candidate = [root / name for name in ("active", "config", "journal", "candidate")]
            active.write_text("source: https://example.com/previous")
            config.write_text("rules: ['MATCH,DIRECT']")
            candidate.write_text("rules: ['MATCH,REJECT']")
            with patch.multiple(rulesets, ACTIVE=active, CONFIG=config, JOURNAL=journal, RUNTIME=root), \
                 patch.object(rulesets.reload, "reload", return_value=0) as reload, \
                 patch.object(rulesets.rules, "live", return_value=["missing"]):
                with self.assertRaisesRegex(RuntimeError, "unavailable"):
                    rulesets.commit(candidate, "source: https://example.com/candidate", "fixture")
            self.assertIn("previous", active.read_text())
            self.assertIn("DIRECT", config.read_text())
            self.assertFalse(journal.exists())
            self.assertEqual([call.args[2] for call in reload.call_args_list], [candidate, config])

    def test_startup_recovers_interrupted_two_file_commit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            active, config, journal = [root / name for name in ("active", "config", "journal")]
            active.write_text("previous")
            config.write_text("candidate config written before the interruption")
            journal.write_text(json.dumps({
                "config": "previous configuration", "next": hashlib.sha256(b"new source").hexdigest(),
            }))
            with patch.multiple(rulesets, ACTIVE=active, CONFIG=config, JOURNAL=journal):
                rulesets.recover()
            self.assertEqual(config.read_text(), "previous configuration")
            self.assertFalse(journal.exists())


class RuleProviderRefreshTests(unittest.TestCase):
    def setUp(self):
        cleanup = ExitStack()
        self.addCleanup(cleanup.close)
        root = Path(cleanup.enter_context(tempfile.TemporaryDirectory()))
        self.active = root / "active.yaml"
        self.config = root / "config.yaml"
        self.candidate = root / "candidate.yaml"
        self.cache = root / "cache"
        self.provider_url = "https://example.com/games.list"
        self.payload = "old-game.example\n"
        game_provider = {
            "type": "http", "behavior": "domain", "format": "text", "url": self.provider_url,
        }
        subscription = {
            "type": "file", "behavior": "domain", "format": "text",
            "path": "rule-providers/subscription/Games",
        }
        subscription_file = self.cache / subscription["path"]
        subscription_file.parent.mkdir(parents=True)
        subscription_file.write_text("subscription.example\n")
        game_rules = ["RULE-SET,Games,DIRECT", "IP-CIDR,192.0.2.10/32,DIRECT,no-resolve"]
        self.config.write_text(rulesets.encode({
            "rules": [*game_rules, "RULE-SET,subscription-Games,出口", "MATCH,出口"],
            "rule-providers": {"Games": game_provider, "subscription-Games": subscription},
        }))
        cleanup.enter_context(patch.multiple(rulesets, ACTIVE=self.active, CACHE=self.cache))
        cleanup.enter_context(patch.object(rulesets.rules, "validate_bundle"))
        self.clock = cleanup.enter_context(patch.object(rulesets.rules.time, "time", return_value=1_000_000))
        self.fetch = cleanup.enter_context(patch.object(rulesets, "get", side_effect=self.download))
        rulesets.rules.prepare(self.config, self.cache, fetch=rulesets.fetch_provider)
        self.installed = rulesets.rules.read_config(self.config)
        self.active.write_text(rulesets.encode({
            "source": "https://example.com/rules.yaml", "rules": game_rules,
            "rule-providers": {
                "Games": game_provider,
                "Unused": {**game_provider, "url": "https://example.com/unused.list"},
            },
            "pinned-providers": {"Games": self.installed["rule-providers"]["Games"]},
        }))
        self.original_config = self.config.read_bytes()
        self.original_active = self.active.read_bytes()
        self.fetch.reset_mock()

    def download(self, url, path, _limit):
        self.assertEqual(url, self.provider_url)
        path.write_text(self.payload)

    def test_refresh_updates_only_required_curated_providers(self):
        self.clock.return_value += 86400
        self.payload = "new-game.example\n"

        self.assertTrue(rulesets.stage_provider_refresh(self.config, self.candidate))

        staged = rulesets.rules.read_config(self.candidate)
        game = staged["rule-providers"]["Games"]
        old_game = self.installed["rule-providers"]["Games"]
        self.assertEqual(staged, {
            **self.installed,
            "rule-providers": {**self.installed["rule-providers"], "Games": game},
        })
        self.assertNotEqual(game["path"], old_game["path"])
        self.assertEqual((self.cache / game["path"]).read_text(), self.payload)
        self.assertEqual((self.cache / old_game["path"]).read_text(), "old-game.example\n")
        self.fetch.assert_called_once()
        self.assertEqual(self.config.read_bytes(), self.original_config)
        self.assertEqual(self.active.read_bytes(), self.original_active)

    def test_fresh_verified_bundle_avoids_a_second_download(self):
        self.clock.return_value += 3600

        self.assertFalse(rulesets.stage_provider_refresh(self.config, self.candidate))

        self.fetch.assert_not_called()

    def test_stale_bundle_download_failure_leaves_installed_files_unchanged(self):
        self.clock.return_value += 86400
        self.fetch.side_effect = OSError("offline")

        with self.assertRaisesRegex(ValueError, "rule provider download failed: Games"):
            rulesets.stage_provider_refresh(self.config, self.candidate)

        self.fetch.assert_called_once()
        self.assertEqual(self.config.read_bytes(), self.original_config)
        self.assertEqual(self.active.read_bytes(), self.original_active)

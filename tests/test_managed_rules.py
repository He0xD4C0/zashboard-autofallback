"""Regression checks for the managed policy compiler and official snapshot."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from panel import managed_rules, rule_preview


OFFICIAL = {
    "private_domains": ["+.lan"],
    "private_ips": ["192.168.0.0/16"],
    "overseas_domains": ["+.bilibili.tv"],
    "mainland_domains": ["+.Bilibili.com", "+.bilibili.tv", "+.bilibili.com"],
    "mainland_ips": ["223.5.5.0/24"],
}


class ManagedRuleTests(unittest.TestCase):
    def test_compiles_one_ordered_rules_list_and_inline_providers(self):
        groups = [
            {"name": "Early", "target": "DIRECT", "domains": ["+.overlap.example"]},
            {"name": "Late", "target": "出口", "domains": ["+.overlap.example"], "ips": ["203.0.113.0/24"]},
        ]
        overrides = ["DOMAIN, app.overlap.example ,出口", "IP-CIDR,2001:db8::/32,DIRECT"]

        compiled = managed_rules.compile_rules(OFFICIAL, groups, overrides)

        self.assertEqual(compiled["rules"], [
            "RULE-SET,managed-private-domains,DIRECT",
            "RULE-SET,managed-private-ips,DIRECT,no-resolve",
            "DOMAIN,app.overlap.example,出口",
            "AND,((NETWORK,UDP),(DOMAIN,app.overlap.example)),REJECT",
            "IP-CIDR6,2001:db8::/32,DIRECT,no-resolve",
            "RULE-SET,managed-group-1-domains,DIRECT",
            "RULE-SET,managed-group-2-domains,出口",
            "AND,((NETWORK,UDP),(RULE-SET,managed-group-2-domains)),REJECT",
            "RULE-SET,managed-group-2-ips,出口,no-resolve",
            "AND,((NETWORK,UDP),(RULE-SET,managed-group-2-ips,no-resolve)),REJECT",
            "DOMAIN,www.gstatic.com,出口",
            "AND,((NETWORK,UDP),(DOMAIN,www.gstatic.com)),REJECT",
            "DOMAIN,connectivitycheck.gstatic.com,出口",
            "AND,((NETWORK,UDP),(DOMAIN,connectivitycheck.gstatic.com)),REJECT",
            "RULE-SET,managed-overseas-domains,出口",
            "AND,((NETWORK,UDP),(RULE-SET,managed-overseas-domains)),REJECT",
            "RULE-SET,managed-mainland-domains,DIRECT",
            "AND,((NOT,((DOMAIN-REGEX,.+))),(RULE-SET,managed-mainland-ips,no-resolve)),DIRECT",
            "NETWORK,UDP,出口",
            "NETWORK,UDP,REJECT",
            "MATCH,出口",
        ])
        providers = compiled["rule-providers"]
        self.assertTrue(all(set(provider) == {"type", "behavior", "payload"} and provider["type"] == "inline"
                            for provider in providers.values()))
        self.assertEqual(providers["managed-mainland-domains"]["payload"], ["+.bilibili.com", "+.bilibili.tv"])
        self.assertEqual(providers["managed-mainland-ips"]["payload"], ["223.5.5.0/24"])

    def test_preview_reports_provider_content_without_spurious_moves(self):
        group = {"id": "test", "name": "External", "target": "DIRECT", "domains": ["old.example"]}

        def rows(external, overrides):
            origins = []
            config = managed_rules.compile_rules(OFFICIAL, [external], overrides, origins=origins)
            return rule_preview.ordered_rows(config, origins)

        original = rows(group, ["DOMAIN,kept.example,DIRECT"])
        updated = rows({**group, "domains": ["new.example"]},
                       ["DOMAIN,added.example,出口", "DOMAIN,kept.example,DIRECT"])
        diff = rule_preview.changes(original, updated)
        self.assertEqual([row["changes"] for row in diff], [["added"], ["added"], ["provider"]])
        self.assertEqual(diff[-1]["before"]["providerCount"], diff[-1]["after"]["providerCount"])
        self.assertEqual(diff[-1]["before"]["rule"], diff[-1]["after"]["rule"])

    def test_rejects_malformed_snapshot_and_unsupported_overrides(self):
        with self.assertRaisesRegex(ValueError, "official rules are empty"):
            managed_rules.compile_rules({**OFFICIAL, "mainland_domains": []})
        with self.assertRaisesRegex(ValueError, "invalid domain entry"):
            managed_rules.compile_rules({**OFFICIAL, "private_domains": ["https://example.org/"]})
        with self.assertRaisesRegex(ValueError, "unsupported target"):
            managed_rules.compile_rules(OFFICIAL, [{"name": "Ads", "target": "REJECT", "domains": ["example.org"]}])
        for override in ("DOMAIN,example.org,REJECT", "MATCH,DIRECT", "RULE-SET,Old,DIRECT"):
            with self.subTest(override=override), self.assertRaises(ValueError):
                managed_rules.compile_rules(OFFICIAL, overrides=[override])

    def test_fetches_all_official_lists_at_one_revision(self):
        revision = "a" * 40
        sources = {f"{managed_rules.META_RAW_URL}/{revision}/geo/{filename}": "\n".join(OFFICIAL[key])
                   for key, filename in managed_rules.OFFICIAL_FILES.items()}
        requested = []

        def fetch(url, destination, _limit):
            requested.append(url)
            if url == managed_rules.META_REF_URL:
                destination.write_text(json.dumps({"object": {"sha": revision}}))
            else:
                destination.write_text(sources[url])

        snapshot = managed_rules.fetch_official(fetch)

        self.assertEqual(requested[0], managed_rules.META_REF_URL)
        self.assertCountEqual(requested[1:], sources)
        self.assertEqual(snapshot, managed_rules.validate_official({**OFFICIAL, "revision": revision}))

    def test_does_not_fetch_a_malformed_revision(self):
        def fetch(*_):
            self.fail("an invalid revision must be rejected before fetching source files")

        with self.assertRaisesRegex(ValueError, "invalid MetaCubeX rules commit"):
            managed_rules.fetch_official(fetch, revision="meta")

    def test_parses_validated_yaml_and_text_sources(self):
        with TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            source.write_text("payload: ['+.Example.org', 'www.example.org', '.Example.net', '*.*.example.com']\n")
            self.assertEqual(managed_rules.parse_source(source, "domain", "yaml"),
                             ["+.example.org", "www.example.org", ".example.net", "*.*.example.com"])
            source.write_text("# user ranges\n2001:0db8::/32\n192.0.2.0/24\n192.0.2.0/24\n")
            self.assertEqual(managed_rules.parse_source(source, "ipcidr", "text"),
                             ["2001:db8::/32", "192.0.2.0/24"])
            source.write_text("payload: this is not a list\n")
            with self.assertRaisesRegex(ValueError, "payload must be a list"):
                managed_rules.parse_source(source, "domain", "yaml")

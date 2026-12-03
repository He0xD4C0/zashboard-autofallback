"""Compile and publish a complete configuration with one production node."""

import fcntl
import ipaddress
import logging
import os
import secrets
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import yaml

from panel import (exit_verification, jobs, make_probe_config, managed_nodes, managed_rules, managed_store,
                   merge, rule_preview, rulesets, score, subscriptions)
from panel.runtime import API, ARTIFACTS, CACHE, CONFIG, DATA, PROBE_CONFIG, PROBE_DIR, RUNTIME, atomic_copy, controller
from tools import reload, rules

LOG = logging.getLogger(__name__)


def outside_mainland(networks):
    result = []
    for address, maximum in ((ipaddress.IPv4Address, 2**32), (ipaddress.IPv6Address, 2**128)):
        ranges = sorted((int(net.network_address), int(net.broadcast_address))
                        for net in map(ipaddress.ip_network, networks) if isinstance(net.network_address, address))
        end = 0
        for first, last in ranges:
            if end < first:
                result.extend(map(str, ipaddress.summarize_address_range(address(end), address(first - 1))))
            end = max(end, last + 1)
        if end < maximum:
            result.extend(map(str, ipaddress.summarize_address_range(address(end), address(maximum - 1))))
    return result


def production_config(base, node, routing):
    official = routing.official
    document = deepcopy(base)
    for key in ("proxy-providers", "sub-rules", "rule-providers"):
        document.pop(key, None)
    document.update(routing.config)
    document["proxies"] = [node.proxy]
    document["proxy-groups"] = [{"name": merge.EXIT_GROUP, "type": "select", "proxies": [node.name]}]
    document["geo-auto-update"] = False
    document["geox-url"] = dict.fromkeys(("geoip", "mmdb", "geosite", "asn"), "")
    dns = document.get("dns")
    if dns and dns.get("fallback"):
        prior = dns.get("fallback-filter", {})
        fallback = {"geoip": False, "ipcidr": list(prior.get("ipcidr", [])), "domain": list(prior.get("domain", []))}
        if prior.get("geoip"):
            if prior.get("geoip-code", "CN").upper() != "CN":
                raise ValueError("only a mainland geoip DNS fallback is supported")
            fallback["ipcidr"].extend(outside_mainland(official["mainland_ips"]))
        for group in prior.get("geosite", []):
            if group != "geolocation-!cn":
                raise ValueError("unsupported DNS fallback geosite in the startup template")
            fallback["domain"].extend(official["overseas_domains"])
        dns["fallback-filter"] = fallback
    return document


def _node_sources(document, cache, legacy_cache, scratch, refresh):
    result = [(managed_store.LOCAL_GROUP, merge._local_nodes())]
    errors, staged = {}, []
    for group in document["subscriptions"]:
        if not group["enabled"]:
            continue
        for source in group["sources"]:
            if not source["enabled"]:
                continue
            destination = managed_store.source_cache(cache, source)
            old = managed_store.subscription_cache(destination, legacy_cache, source)
            candidate = scratch / source["id"]
            entry = {"name": source["id"], "url": source["url"]}
            metadata = {}
            doc = (subscriptions.download(entry, candidate, timeout=25, size_limit=16 * 1024**2, details=metadata)
                   if refresh else None)
            if doc is not None:
                staged.append((candidate, destination, metadata))
            else:
                doc = subscriptions.load_source(old, source["id"]) if old.is_file() else None
                if refresh:
                    errors[source["id"]] = "Source unavailable; using the last successful download"
            if doc is None:
                if not refresh:
                    continue
                raise RuntimeError(f"Subscription {source['name']} has no usable cached nodes")
            proxies = [proxy for proxy in doc["proxies"] if isinstance(proxy, dict) and isinstance(proxy.get("name"), str)]
            result.append((source["id"], proxies))
    return [(origin, [proxy for proxy in proxies if not merge._blocked(proxy["name"])])
            for origin, proxies in result], errors, staged


def _rules_sources(document, cache, scratch, binary):
    groups, errors, staged = [], {}, []
    for group in document["rules"]:
        if not group["enabled"]:
            continue
        data = {"id": group["id"], "name": group["name"], "target": group["target"], "domains": [], "ips": []}
        for source in group["sources"]:
            if not source["enabled"]:
                continue
            target = scratch / source["id"]
            saved = managed_store.source_cache(cache, source)
            try:
                rulesets.get(source["url"], target, rulesets.PROVIDER_LIMIT)
                entries = managed_rules.parse_source(target, source["behavior"], source["format"], binary)
                staged.append((target, saved))
            except (OSError, RuntimeError, ValueError):
                try:
                    entries = managed_rules.parse_source(saved, source["behavior"], source["format"], binary)
                except (OSError, RuntimeError, ValueError):
                    raise RuntimeError(f"Ruleset {source['name']} has no usable cached rules") from None
                errors[source["id"]] = "Source unavailable; using the last successful download"
            data["domains" if source["behavior"] == "domain" else "ips"].extend(entries)
        if data["domains"] or data["ips"]:
            groups.append(data)
    return groups, errors, staged


class ManagedControl:
    def __init__(self, subscription_pool, subscription_cache, secret, interval_seconds=managed_nodes.HEALTH_INTERVAL_SECONDS):
        self.lock = threading.RLock()
        self.directory = DATA / "panel"
        self.state_path = self.directory / "managed.json"
        self.health_path = self.directory / "node-health.json"
        self.patrol_path = self.directory / "patrol.json"
        self.official_path = self.directory / "official-rules.json"
        self.journal = self.directory / ".managed-publish.json"
        self.cache = self.directory / "source-cache"
        self.secret = secret
        self._preview = None
        self._preview_timer = None
        self.subscription_pool = subscription_pool
        self.subscription_cache = subscription_cache
        self.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._recover()
        if self.state_path.is_file():
            self.state = managed_store.read(self.state_path)
            check = self.state.get("exitVerification")
            if check and check["status"] == "pending":
                self._store({**self.state, "exitVerification": {
                    **check, "status": "failed", "checkedAt": subscriptions.timestamp(), "reason": "interrupted",
                }})
        else:
            try:
                overrides = rulesets.editable_document().get("local-rules") or []
            except FileNotFoundError:
                overrides = []
            draft = managed_store.initial_document(subscription_pool, overrides, managed_rules.validate_overrides)
            self.state = managed_store.initial_state(draft)
        saved_health = managed_store.read(self.health_path) if self.health_path.is_file() else None
        self.health = managed_nodes.NodeHealth.from_dict(saved_health, interval_seconds)

    def _recover(self):
        if not self.journal.is_file():
            return False
        journal = managed_store.read(self.journal)
        if self.state_path.is_file() and managed_store.digest(self.state_path.read_text()) == journal["next"]:
            self.journal.unlink()
            return False
        rules.atomic_text(CONFIG, journal["config"])
        if journal["probe"] is not None:
            rules.atomic_text(PROBE_CONFIG, journal["probe"])
        else:
            PROBE_CONFIG.unlink(missing_ok=True)
        self.journal.unlink()
        return True

    def _store(self, state):
        managed_store.write(self.state_path, state)
        self.state = state

    def pool(self):
        return tuple(map(managed_nodes.Node.from_dict, self.state["candidates"]))

    def revisions(self):
        with self.lock:
            return managed_store.revision_fields(self.state)

    def listing(self, kind):
        with self.lock:
            result = managed_store.listing(self.state, kind, self.cache, self.subscription_cache)
            if kind == "rules":
                result["localConflicts"] = managed_rules.local_conflicts(managed_rules.validate_overrides(result["localRules"]))
            return result

    def validate_local_rule(self, body):
        with self.lock:
            managed_store.assert_revision(self.state, body)
            overrides = managed_rules.validate_overrides(self.state["draft"]["localRules"])
            index = body.get("index")
            if type(index) is not int or not 0 <= index <= len(overrides):
                raise ValueError("invalid rule index")
            entry = body.get("rule")
            if not isinstance(entry, str) or not entry.strip() or len(entry) > 2048 or any(ord(c) < 32 for c in entry):
                return {"valid": False, "error": "syntax"}
            try:
                normalized = managed_rules.normalize_override(entry.strip())
            except managed_rules.InvalidRule as exc:
                return {"valid": False, "error": exc.code}
            overrides[index:index + 1] = [normalized]
            conflicts = [pair for pair in managed_rules.local_conflicts(overrides)
                         if index + 1 in (pair["first"], pair["second"])]
            return {"valid": True, "conflicts": conflicts}

    def edit(self, kind, body):
        with self.lock:
            managed_store.assert_revision(self.state, body)
            draft = deepcopy(self.state["draft"])
            if kind == "rules" and body["action"] == "local-rules":
                draft["localRules"] = managed_rules.validate_overrides(body.get("rules"))
            else:
                managed_store.update_groups(draft, kind, body)
            if draft != self.state["draft"]:
                self.clear_rule_preview()
                self._store({**self.state, "revision": self.state["revision"] + 1, "draft": draft})

    def preview_entry(self, body):
        with self.lock:
            group = managed_store.find(self.state["draft"]["subscriptions"], body.get("groupId"), "group")
            source = next((item for item in group["sources"] if item["id"] == body.get("id")), None)
            if "url" in body:
                subscriptions.checked_url(body["url"])
                return {"name": managed_store.label(body.get("name", (source or {}).get("name"))),
                        "url": body["url"]}, None, None
            if source is None:
                raise ValueError("source not found")
            base = managed_store.source_cache(self.cache, source)
            return source, managed_store.subscription_cache(base, self.subscription_cache, source), base

    def _official(self, refresh):
        if refresh or not self.official_path.is_file():
            try:
                return managed_rules.fetch_official(rulesets.get), None
            except (OSError, RuntimeError, ValueError):
                if not self.official_path.is_file():
                    raise RuntimeError("MetaCubeX official rules are unavailable") from None
                return managed_store.read(self.official_path), "MetaCubeX source unavailable; using the verified rules"
        return managed_store.read(self.official_path), None

    def _prepare_routing(self, binary, scratch, draft, refresh):
        official, warning = self._official(refresh)
        groups, errors, staged = _rules_sources(draft, self.cache, scratch, binary)
        warnings = []
        if warning:
            errors["official"] = warning
            warnings.append({"source": "MetaCubeX", "group": None})
        for group in draft["rules"]:
            for source in group["sources"]:
                if source["id"] in errors:
                    warnings.append({"source": source["name"], "group": group["name"]})
        origins = []
        config = managed_rules.compile_rules(official, groups, draft["localRules"], origins=origins)
        return rule_preview.Routing(official, config, origins, warnings, errors, staged)

    def clear_rule_preview(self, expected=None):
        with self.lock:
            if expected is not None and self._preview is not expected:
                return
            preview, self._preview = self._preview, None
            if preview is not None:
                preview.directory.cleanup()
            if self._preview_timer is not None:
                self._preview_timer.cancel()
                self._preview_timer = None

    def preview_rules(self, binary, revision):
        with self.lock:
            state = self.state
            managed_store.assert_revision(state, {"revision": revision})
        directory = tempfile.TemporaryDirectory(prefix="managed-rules-preview-")
        try:
            current = rules.read_config(CONFIG)
            before = rule_preview.ordered_rows(
                current, state.get("ruleOrigins") or rule_preview.legacy_origins(current, state["published"]),
            )
            routing = self._prepare_routing(binary, Path(directory.name), state["draft"], True)
            after = rule_preview.ordered_rows(routing.config, routing.origins)
            with self.lock:
                if self.state is not state:
                    raise RuntimeError("Panel settings changed while preparing the preview")
                self.clear_rule_preview()
                preview = rule_preview.Preview(
                    secrets.token_hex(16), revision, state["activeRevision"], state.get("routingFingerprint"),
                    binary, time.monotonic() + rule_preview.PREVIEW_TTL, directory, routing,
                )
                self._preview = preview
                timer = threading.Timer(rule_preview.PREVIEW_TTL, self.clear_rule_preview, args=(preview,))
                timer.daemon = True
                self._preview_timer = timer
                timer.start()
            return {
                "previewId": preview.id, "revision": revision, "activeRevision": preview.active_revision,
                "ttlSeconds": rule_preview.PREVIEW_TTL,
                "subscriptionsPending": state["draft"]["subscriptions"] != state["published"]["subscriptions"],
                "warnings": routing.warnings, "conflicts": managed_rules.local_conflicts(state["draft"]["localRules"]),
                "rows": [row for _, row in after], "diff": rule_preview.changes(before, after),
            }
        except Exception:
            directory.cleanup()
            raise

    def check_rule_preview(self, binary, body):
        with self.lock:
            managed_store.assert_revision(self.state, body)
            token = body.get("previewId")
            if token is None and not managed_store.rules_pending(self.state):
                return None
            preview = self._preview
            if not token:
                raise RuntimeError("Preview the pending rule changes before applying")
            if (not preview or token != preview.id or preview.revision != body["revision"]
                    or preview.active_revision != self.state["activeRevision"] or preview.binary != binary
                    or preview.fingerprint != self.state.get("routingFingerprint") or time.monotonic() >= preview.expires):
                raise RuntimeError("Routing preview is stale or expired; generate a new preview")
            return preview

    @contextmanager
    def apply_preview(self, binary, body):
        with self.lock:
            preview = self.check_rule_preview(binary, body)
            if preview is not None:
                self._preview = None
                self.clear_rule_preview()
        try:
            yield preview
        finally:
            if preview is not None:
                preview.directory.cleanup()

    def _prepare(self, binary, scratch, config, pool):
        candidate = scratch / CONFIG.name
        private = scratch / PROBE_CONFIG.name
        rules.atomic_text(candidate, rulesets.encode(config))
        probe = make_probe_config.build({"proxies": [node.proxy for node in pool]}, 7899, self.secret, "127.0.0.1:9190")
        rules.atomic_text(private, rulesets.encode(probe))
        jobs.check(candidate, CACHE, binary=binary)
        jobs.check(private, PROBE_DIR, binary=binary)
        return candidate, private

    def _publish(self, candidate, private, configuration, state, *, live, disconnect=False):
        state = {**state, "publishId": secrets.token_hex(16)}
        with (RUNTIME / ".controller.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            previous = CONFIG.read_text(encoding="utf-8")
            prior_probe = PROBE_CONFIG.read_text(encoding="utf-8") if PROBE_CONFIG.is_file() else None
            record = {"config": previous, "probe": prior_probe, "next": managed_store.digest(managed_store.encode(state))}
            managed_store.write(self.journal, record)
            try:
                if live:
                    if reload.reload(API, self.secret, candidate, retries=1, delay=0):
                        raise RuntimeError("Mihomo rejected the new configuration")
                    self._verify_live(configuration)
                atomic_copy(candidate, CONFIG)
                if private is not None:
                    atomic_copy(private, PROBE_CONFIG)
                self._store(state)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                if self._recover() and live and reload.reload(API, self.secret, CONFIG, retries=2, delay=1):
                    raise RuntimeError("configuration rollback requires a core restart") from None
                raise
            self.journal.unlink()
        if disconnect:
            import urllib.request
            request = urllib.request.Request(API + "/connections", method="DELETE",
                                             headers={"Authorization": "Bearer " + self.secret})
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=3):
                    pass
            except OSError:
                return "Node switched; existing connections could not be closed"
        return None

    def _verify_live(self, config):
        expected = config["proxies"][0]["name"]
        exit_group = controller("/proxies/" + quote(merge.EXIT_GROUP, safe=""), secret=self.secret)
        if exit_group.get("all") != [expected] or exit_group.get("now") != expected:
            raise RuntimeError("Mihomo did not activate the expected single node")
        providers = controller("/providers/rules", secret=self.secret)["providers"]
        expected = config["rule-providers"]
        if providers.keys() != expected.keys() or any(
            provider.get("ruleCount") != len(expected[name]["payload"]) or provider.get("vehicleType") != "Inline"
            for name, provider in providers.items()
        ):
            raise RuntimeError("Mihomo did not load the expected inline rules")

    def _scores(self, pool):
        table = merge._score_table()
        return {node.id: table[node.name][0] for node in pool if node.name in table}

    def _probe(self, binary, pool, active_id=None):
        with score.scoring_kernel([node.name for node in pool], self.secret,
                                  proxies=[node.proxy for node in pool], binary=binary,
                                  listeners_enabled=False) as (api, _):
            now = time.time()

            def measure(node):
                try:
                    controller_url = API if node.id == active_id else api
                    return node, managed_nodes.probe_node(node.name, controller_url, secret=self.secret), True
                except managed_nodes.ProbeUnavailable:
                    return node, None, False

            with ThreadPoolExecutor(max_workers=min(16, len(pool))) as workers:
                results = list(workers.map(measure, pool))
        return now, results

    def _pick(self, binary, pool, current):
        retained = None
        if current is not None:
            retained = managed_nodes.find_node(pool, current.id)
            if retained is not None and current.revision == retained.revision:
                return retained
        now, results = self._probe(binary, pool)
        scores = self._scores(pool)
        ready = []
        with self.lock:
            for node, delay, observed in results:
                self.health.observe(node, delay, now=now, probe_available=observed)
                if observed and delay is not None:
                    ready.append((node, delay))
        if not ready:
            raise RuntimeError("No candidate could pass the exit health probe; running configuration retained")
        ready.sort(key=lambda item: (item[0] != retained, -scores.get(item[0].id, 0), item[1]))
        return ready[0][0]

    def activate(self, binary, *, revision=None, initial=False, preview=None):
        with tempfile.TemporaryDirectory(prefix=".managed-", dir=ARTIFACTS) as directory:
            scratch = ARTIFACTS / directory
            state = self.state
            if initial and state["published"] is not None:
                if not CONFIG.is_file() or not PROBE_CONFIG.is_file():
                    raise RuntimeError("Published configuration is missing")
                jobs.check(CONFIG, CACHE, binary=binary)
                return
            if revision is not None:
                managed_store.assert_revision(state, {"revision": revision})
            draft = state["draft"] if initial or revision is not None else state["published"]
            tagged, errors, staged = _node_sources(draft, self.cache, self.subscription_cache, scratch, not initial)
            pool = managed_nodes.build_pool(tagged)
            current = managed_nodes.find_node(self.pool(), state["activeId"])
            if initial:
                legacy = tuple(rules.read_config(CONFIG).get("proxies") or [])
                old = managed_nodes.build_pool([("legacy-installed", legacy)])
                by_spec = {node.revision: node for node in pool}
                memberships = {node.id for node in pool}
                missing = [node for node in old if node.revision not in by_spec]
                pool = (*pool, *missing)
                active = managed_nodes.find_node(old, legacy_name=os.environ.get("PANEL_MIGRATION_ACTIVE"))
                active = active or (old[0] if old else None)
                chosen = (by_spec.get(active.revision, active) if active else None)
                if chosen and chosen.id not in memberships and chosen not in missing:
                    pool = (*pool, chosen)
            else:
                chosen = None
            if not pool:
                raise RuntimeError("At least one eligible node is required")
            chosen = chosen or self._pick(binary, pool, current)
            routing = preview.routing if preview else self._prepare_routing(binary, scratch, draft, not initial)
            errors.update(routing.errors)
            config = production_config(merge.startup_config(merge.read_startup_template()), chosen, routing)
            candidate, private = self._prepare(binary, scratch, config, pool)
            next_state = {**state, "published": draft, "candidates": [node.to_dict() for node in pool],
                          "activeId": chosen.id, "exitVerification": None,
                          "officialRevision": routing.official.get("revision"), "lastErrors": errors,
                          "routingFingerprint": rule_preview.fingerprint(routing.config), "ruleOrigins": routing.origins}
            if initial or revision is not None:
                next_state["activeRevision"] = state["revision"]
            if initial:
                next_state["preferredId"] = chosen.id if os.environ.get("PANEL_MIGRATION_ACTIVE") else None
            official_candidate = scratch / self.official_path.name
            managed_store.write(official_candidate, routing.official)
            with self.lock:
                if self.state is not state:
                    raise RuntimeError("Panel settings changed while preparing the candidate configuration")
                self._publish(candidate, private, config, next_state, live=not initial)
                for source, destination in [(official_candidate, self.official_path), *routing.staged]:
                    try:
                        atomic_copy(source, destination)
                    except OSError:
                        LOG.warning("Routing was published; retaining the prior cache for %s", destination.name)
                for source, destination, metadata in staged:
                    try:
                        subscriptions.cache_download(source, destination, metadata)
                    except OSError:
                        LOG.warning("Routing was published; could not save the subscription snapshot")

    def nodes(self, auto_fallback):
        with self.lock:
            pool = self.pool()
            scores = self._scores(pool)
            state = self.state
            groups = {source["id"]: group["id"] for group in (state["published"] or state["draft"])["subscriptions"]
                      for source in group["sources"]}
            result = []
            for node in pool:
                observation = self.health.latest(node)
                delay = observation.delay_ms if observation else None
                unknown = observation is None or not observation.probe_available
                result.append({"id": node.id, "name": node.name, "sourceId": node.origin,
                               "groupId": groups.get(node.origin), "score": scores.get(node.id), "latencyMs": delay,
                               "health": "unknown" if unknown else ("healthy" if delay is not None else "unhealthy"),
                               "lastChecked": datetime.fromtimestamp(observation.at, timezone.utc).isoformat() if observation else None,
                               "eligible": delay is not None})
            check = state.get("exitVerification")
            return {**self.revisions(), "activeId": state["activeId"], "preferredId": state["preferredId"],
                    "exitVerification": ({key: value for key, value in check.items() if key != "previousPreferredId"}
                                         if check else None),
                    "autoFallback": auto_fallback, "fallbackIntervalSeconds": self.health.interval_seconds,
                    "nodes": result}

    def require_healthy(self, binary, node):
        _, results = self._probe(binary, (node,))
        if results[0][1] is None:
            raise RuntimeError("The selected node did not pass the HTTP 204 health probe")

    def probe_one(self, binary, node_id):
        pool = self.pool()
        node = managed_nodes.find_node(pool, node_id)
        if node is None:
            raise ValueError("node not found")
        now, [(_, delay, observed)] = self._probe(binary, (node,), active_id=self.state["activeId"])
        with self.lock:
            self.health.observe(node, delay, now=now, probe_available=observed)
            managed_store.write(self.health_path, self.health.to_dict(pool))
        if not observed:
            raise RuntimeError("The probe service did not return a result")

    def check_rollback(self, selection_id, target_id):
        with self.lock:
            check = self.state.get("exitVerification")
            if not (check and check["selectionId"] == selection_id and check["status"] == "failed"
                    and check["previousId"] == target_id and check["nodeId"] == self.state["activeId"]):
                raise RuntimeError("The exit selection has changed; reload before switching back")

    def switch(self, binary, node, *, preferred=False, disconnect=False, rollback_of=None):
        message = None
        with self.lock, tempfile.TemporaryDirectory(prefix=".switch-node-", dir=ARTIFACTS) as directory:
            previous = self.state["activeId"]
            old_check = self.state.get("exitVerification") or {}
            next_state = {**self.state, "activeId": node.id, "exitVerification": None}
            if preferred:
                if rollback_of is not None:
                    self.check_rollback(rollback_of, node.id)
                next_state["preferredId"] = old_check["previousPreferredId"] if rollback_of else node.id
                check = {"nodeId": node.id, "selectionId": secrets.token_hex(16),
                         "previousId": previous if previous != node.id else old_check.get("previousId"),
                         "previousPreferredId": (self.state["preferredId"] if previous != node.id
                                                 else old_check.get("previousPreferredId")),
                         "status": "pending", "checkedAt": None, "reason": None}
                next_state["exitVerification"] = check
            if previous == node.id:
                self._store(next_state)
            else:
                config = rules.read_config(CONFIG)
                config["proxies"] = [node.proxy]
                config["proxy-groups"][0]["proxies"] = [node.name]
                path = ARTIFACTS / directory / CONFIG.name
                rules.atomic_text(path, rulesets.encode(config))
                jobs.check(path, CACHE, binary=binary)
                message = self._publish(path, None, config, next_state, live=True, disconnect=disconnect)
        if preferred:
            reason = exit_verification.verify(node.name, self.secret)
            with self.lock:
                if self.state.get("exitVerification") == check:
                    self._store({**self.state, "exitVerification": {
                        **check, "status": "failed" if reason else "verified",
                        "reason": reason, "checkedAt": subscriptions.timestamp(),
                    }})
        return message

    def _patrol_history(self):
        try:
            rounds = managed_store.read(self.patrol_path).get("rounds", [])
        except FileNotFoundError:
            return []
        except (OSError, ValueError, AttributeError):
            LOG.warning("Could not read the previous patrol records")
            return []
        return [row for row in rounds if isinstance(row, dict)][-14:] if isinstance(rounds, list) else []

    def _save_patrol(self, rounds):
        try:
            managed_store.write(self.patrol_path, {"rounds": rounds[-14:]})
        except OSError:
            LOG.warning("Could not save the latest patrol record")

    def health_check(self, binary, get_auto_fallback):
        pool = self.pool()
        rounds = self._patrol_history()
        last_switch = next((row for row in reversed(rounds) if row.get("action") == "switched"), None)
        entry = {"at": subscriptions.timestamp(), "candidates": len(pool), "ok": 0, "unmeasured": 0}
        rounds.append(entry)
        if not pool:
            self._save_patrol(rounds)
            return
        active_id = self.state["activeId"]
        active = managed_nodes.find_node(pool, active_id)
        try:
            now, results = self._probe(binary, pool, active_id=active_id)
        except (RuntimeError, OSError, ValueError):
            entry["unmeasured"] = len(pool)
            self._save_patrol(rounds)
            raise
        if last_switch and last_switch.get("awaitingId") != active_id:
            last_switch.pop("awaitingId", None)
        with self.lock:
            for node, delay, observed in results:
                self.health.observe(node, delay, now=now, probe_available=observed)
                entry["unmeasured"] += int(not observed)
                entry["ok"] += int(observed and delay is not None)
                if node.id == active_id and observed and delay is not None and last_switch and last_switch.get("awaitingId") == node.id:
                    last_switch["confirmedAt"] = subscriptions.timestamp()
                    last_switch.pop("awaitingId")
            managed_store.write(self.health_path, self.health.to_dict(pool))
            decision = self.health.choose(pool, active_id, get_auto_fallback(), scores=self._scores(pool), now=now)
            if decision is None:
                self._save_patrol(rounds)
                return
            entry.update(reason=decision.reason, previous=active.name if active else "")
            if active and decision.reason == "hard-failure":
                entry["failedAt"] = subscriptions.timestamp(self.health.failure_since(active))
            attempted_at = subscriptions.timestamp()
            try:
                self.switch(binary, decision.node)
            except Exception:
                entry.update(action="switch-failed", attempted=decision.node.name, attemptedAt=attempted_at)
                self._save_patrol(rounds)
                raise RuntimeError("Mihomo could not activate the candidate exit") from None
            entry.update(action="switched", selected=decision.node.name, switchedAt=subscriptions.timestamp(),
                         awaitingId=decision.node.id)
            self._save_patrol(rounds)
        # Confirm the newly installed node through the live core after publication.
        try:
            delay = managed_nodes.probe_node(decision.node.name, API, secret=self.secret)
        except managed_nodes.ProbeUnavailable:
            delay = None
        if delay is not None:
            entry["confirmedAt"] = subscriptions.timestamp()
            entry.pop("awaitingId")
            self._save_patrol(rounds)
        return decision.reason

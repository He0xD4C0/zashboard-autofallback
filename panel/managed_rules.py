"""Compile the managed routing policy from local snapshots and overrides."""

import ipaddress
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml


DIRECT = "DIRECT"
EXIT = "出口"
TARGETS = {DIRECT, EXIT}
PROBE_HOSTS = ("www.gstatic.com", "connectivitycheck.gstatic.com")
META_REF_URL = "https://api.github.com/repos/MetaCubeX/meta-rules-dat/git/ref/heads/meta"
META_RAW_URL = "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat"
OFFICIAL_FILES = {
    "private_domains": "geosite/private.list",
    "private_ips": "geoip/private.list",
    "overseas_domains": "geosite/geolocation-!cn.list",
    "mainland_domains": "geosite/cn.list",
    "mainland_ips": "geoip/cn.list",
}
SOURCE_LIMIT = 16 * 1024**2
DOMAIN_PATTERN = re.compile(r"(?:\+?\.)?(?:[a-z0-9_-]+|\*)(?:\.(?:[a-z0-9_-]+|\*))*")
REVISION_PATTERN = re.compile(r"[a-f0-9]{40}")


def _entries(value, label):
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{label} must be a list")
    for entry in value:
        if not isinstance(entry, str) or any(ord(char) < 32 for char in entry):
            raise ValueError(f"invalid entry in {label}")
        entry = entry.strip()
        if entry and not entry.startswith("#"):
            yield entry


def _domain(entry):
    domain = entry.lower().removesuffix(".")
    if len(domain.removeprefix("+.").removeprefix(".")) > 253 or not DOMAIN_PATTERN.fullmatch(domain):
        raise ValueError(f"invalid domain entry: {entry}")
    return domain


def _network(entry):
    if "/" not in entry:
        raise ValueError(f"IP entry must be a CIDR: {entry}")
    return ipaddress.ip_network(entry)


def _domain_list(value, label):
    return list(dict.fromkeys(_domain(entry) for entry in _entries(value, label)))


def _ip_list(value, label):
    return list(dict.fromkeys(str(_network(entry)) for entry in _entries(value, label)))


def parse_source(path, behavior, format, binary=None):
    """Read a downloaded domain or IP provider into the compiler's list format."""
    if behavior not in ("domain", "ipcidr"):
        raise ValueError("rule source behavior must be domain or ipcidr")
    path = Path(path)
    if format == "mrs":
        binary = binary or os.environ.get("MIHOMO_BINARY", "mihomo")
        try:
            result = subprocess.run([binary, "convert-ruleset", behavior, "mrs", path, "/dev/stdout"],
                                    capture_output=True, text=True, check=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("could not decode MRS rule source") from exc
        entries = result.stdout.splitlines()
    elif format == "yaml":
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ValueError("rule source contains invalid YAML") from exc
        if not isinstance(doc, dict):
            raise ValueError("YAML rule source must contain a payload list")
        entries = doc.get("payload")
    elif format == "text":
        entries = path.read_text(encoding="utf-8").splitlines()
    else:
        raise ValueError("rule source format must be yaml, text or mrs")
    validate_list = _domain_list if behavior == "domain" else _ip_list
    return validate_list(entries, "rule source payload")


def _revision(value):
    if not isinstance(value, str) or not REVISION_PATTERN.fullmatch(value):
        raise ValueError("invalid MetaCubeX rules commit")
    return value


def validate_official(official):
    if not isinstance(official, dict):
        raise ValueError("official rules must be a mapping")
    result = {}
    for key in OFFICIAL_FILES:
        validate_list = _ip_list if key.endswith("_ips") else _domain_list
        entries = validate_list(official.get(key), key)
        if not entries:
            raise ValueError(f"official rules are empty: {key}")
        result[key] = entries
    if "revision" in official:
        result["revision"] = _revision(official["revision"])
    return result


def fetch_official(get, revision=None):
    """Use the Panel downloader to obtain every list at the same Git commit."""
    with TemporaryDirectory(prefix="managed-rules-") as temporary:
        directory = Path(temporary)
        if revision is None:
            ref = directory / "ref.json"
            get(META_REF_URL, ref, 64 * 1024)
            try:
                revision = json.loads(ref.read_text(encoding="utf-8"))["object"]["sha"]
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("could not determine the MetaCubeX rules commit") from exc
        revision = _revision(revision)

        def load(source):
            key, asset = source
            destination = directory / f"{key}.list"
            get(f"{META_RAW_URL}/{revision}/geo/{asset}", destination, SOURCE_LIMIT)
            return key, destination.read_text(encoding="utf-8").splitlines()

        with ThreadPoolExecutor(max_workers=len(OFFICIAL_FILES)) as workers:
            lists = dict(workers.map(load, OFFICIAL_FILES.items()))
        return validate_official({**lists, "revision": revision})


def validate_groups(groups):
    if not isinstance(groups, (list, tuple)):
        raise ValueError("custom rule groups must be a list")
    normalized = []
    names = set()
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("a custom rule group must be a mapping")
        name = group.get("name")
        target = group.get("target")
        if not isinstance(name, str) or not name.strip() or any(ord(char) < 32 for char in name):
            raise ValueError("invalid custom rule group name")
        if target not in (DIRECT, EXIT):
            raise ValueError(f"unsupported target for group {name}")
        name = name.strip()
        if name.casefold() in names:
            raise ValueError(f"duplicate custom rule group: {name}")
        names.add(name.casefold())
        domains = _domain_list(group.get("domains", ()), f"domains in {name}")
        ips = _ip_list(group.get("ips", ()), f"IP ranges in {name}")
        if not domains and not ips:
            raise ValueError(f"custom rule group is empty: {name}")
        normalized.append({"name": name, "target": target, "domains": domains, "ips": ips})
    return normalized


class InvalidRule(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def normalize_override(entry):
    parts = [part.strip() for part in entry.split(",")]
    if len(parts) < 3:
        raise InvalidRule("syntax", f"invalid routing override: {entry}")
    kind, value, target, *options = parts
    kind = kind.upper()
    if target not in TARGETS:
        raise InvalidRule("target", f"unsupported target in override: {entry}")
    if kind in {"DOMAIN", "DOMAIN-SUFFIX"} and not options:
        try:
            value = _domain(value)
        except ValueError as exc:
            raise InvalidRule("domain", str(exc)) from exc
        if value.startswith(("+.", ".")) or "*" in value:
            raise InvalidRule("domain", f"unexpected wildcard in override: {entry}")
    elif kind in {"IP-CIDR", "IP-CIDR6"} and options in ([], ["no-resolve"]):
        try:
            network = _network(value)
        except ValueError as exc:
            raise InvalidRule("cidr", str(exc)) from exc
        kind = "IP-CIDR" if network.version == 4 else "IP-CIDR6"
        value = str(network)
        options = ["no-resolve"]
    else:
        raise InvalidRule("type", f"unsupported routing override: {entry}")
    return ",".join([kind, value, target, *options])


def validate_overrides(overrides):
    return [normalize_override(entry) for entry in _entries(overrides, "overrides")]


def local_conflicts(overrides):
    conditions = []
    for rule in overrides:
        kind, value, target, *_ = rule.split(",")
        if kind.startswith("IP-CIDR"):
            value = ipaddress.ip_network(value)
        conditions.append((kind, value, target))

    def covers(first, second):
        kind, value, _ = first
        other_kind, other, _ = second
        if kind.startswith("IP-CIDR"):
            return kind == other_kind and other.subnet_of(value)
        if other_kind.startswith("IP-CIDR"):
            return False
        if kind == "DOMAIN":
            return other_kind == kind and value == other
        return value == other or other.endswith("." + value)

    conflicts = []
    for index, second in enumerate(conditions):
        for earlier, first in enumerate(conditions[:index]):
            before, after = covers(first, second), covers(second, first)
            if not (before or after):
                continue
            relation = ("duplicate" if first[2] == second[2] else "same-condition") if before and after else (
                "covered" if before else "partial"
            )
            conflicts.append({"first": earlier + 1, "second": index + 1, "target": first[2], "relation": relation})
    return conflicts


def compile_rules(official, groups=(), overrides=(), *, origins=None):
    """Return Mihomo config fragments with a single ordered routing list."""
    official = validate_official(official)
    source_groups = groups
    groups = validate_groups(groups)
    overrides = validate_overrides(overrides)
    rules, providers = [], {}

    def add_rule(predicate, target, *, no_resolve=False, origin=None):
        origin = origin or {"kind": "builtin"}
        if origins is not None:
            origins.append(origin)
        suffix = ",no-resolve" if no_resolve else ""
        rules.append(f"{predicate},{target}{suffix}")
        if target == EXIT:
            # Mihomo skips a matching rule if its adapter cannot carry UDP.
            rules.append(f"AND,((NETWORK,UDP),({predicate}{suffix})),REJECT")
            if origins is not None:
                origins.append({**origin, "kind": "udp"})

    def add_provider(name, behavior, payload):
        providers[name] = {"type": "inline", "behavior": behavior, "payload": payload}
        return f"RULE-SET,{name}"

    add_rule(add_provider("managed-private-domains", "domain", official["private_domains"]), DIRECT, origin={"kind": "private"})
    add_rule(add_provider("managed-private-ips", "ipcidr", official["private_ips"]), DIRECT, no_resolve=True, origin={"kind": "private"})

    for index, override in enumerate(overrides, 1):
        kind, value, target, *options = override.split(",")
        add_rule(f"{kind},{value}", target, no_resolve=bool(options),
                 origin={"kind": "local", "localIndex": index})

    for index, group in enumerate(groups, 1):
        origin = {"kind": "group", "groupId": source_groups[index - 1].get("id"), "groupName": group["name"]}
        if group["domains"]:
            predicate = add_provider(f"managed-group-{index}-domains", "domain", group["domains"])
            add_rule(predicate, group["target"], origin=origin)
        if group["ips"]:
            predicate = add_provider(f"managed-group-{index}-ips", "ipcidr", group["ips"])
            add_rule(predicate, group["target"], no_resolve=True, origin=origin)

    for host in PROBE_HOSTS:
        add_rule(f"DOMAIN,{host}", EXIT)
    add_rule(add_provider("managed-overseas-domains", "domain", official["overseas_domains"]), EXIT)
    add_rule(add_provider("managed-mainland-domains", "domain", official["mainland_domains"]), DIRECT)
    mainland_ip = add_provider("managed-mainland-ips", "ipcidr", official["mainland_ips"])
    add_rule(f"AND,((NOT,((DOMAIN-REGEX,.+))),({mainland_ip},no-resolve))", DIRECT)
    for predicate, target in (("NETWORK,UDP", EXIT), ("NETWORK,UDP", "REJECT"), ("MATCH", EXIT)):
        rules.append(f"{predicate},{target}")
        if origins is not None:
            origins.append({"kind": "builtin"})
    return {"rules": rules, "rule-providers": providers}

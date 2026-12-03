"""Describe an ordered routing candidate without exposing its provider payloads."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections import defaultdict, deque
from dataclasses import dataclass
from tempfile import TemporaryDirectory

from panel import managed_store


PREVIEW_TTL = 600
PROVIDER = re.compile(r"RULE-SET,(managed-[\w-]+)")
GROUP_PROVIDER = re.compile(r"RULE-SET,managed-group-(\d+)-")


@dataclass
class Routing:
    official: dict
    config: dict
    origins: list
    warnings: list
    errors: dict
    staged: list


@dataclass
class Preview:
    id: str
    revision: int
    active_revision: int
    fingerprint: str | None
    binary: str
    expires: float
    directory: TemporaryDirectory
    routing: Routing


def fingerprint(config):
    return managed_store.digest(managed_store.encode([config["rules"], config["rule-providers"]]))


def legacy_origins(config, published):
    local_count = len(published["localRules"])
    local_index = 0
    groups = [group for group in published["rules"] if group["enabled"]
              and any(source["enabled"] for source in group["sources"])]
    generated_groups = {match[1] for rule in config["rules"] if (match := GROUP_PROVIDER.match(rule))}
    # A pre-upgrade build had no group identifiers in its output. Map by order when
    # none of the enabled groups were omitted because their providers were empty.
    group_origins = {str(i): {"groupId": group["id"], "groupName": group["name"]}
                     for i, group in enumerate(groups, 1)} if len(groups) == len(generated_groups) else {}
    origins = []
    for index, rule in enumerate(config["rules"]):
        if rule.startswith("AND,((NETWORK,UDP),") and origins:
            origins.append({**origins[-1], "kind": "udp"})
        elif index < 2:
            origins.append({"kind": "private"})
        elif local_index < local_count:
            local_index += 1
            origins.append({"kind": "local", "localIndex": local_index})
        elif match := GROUP_PROVIDER.match(rule):
            origins.append({"kind": "group", **group_origins.get(match[1], {})})
        else:
            origins.append({"kind": "builtin"})
    return origins


def ordered_rows(config, origins):
    providers = {
        name: (len(spec["payload"]), managed_store.digest(managed_store.encode(sorted(spec["payload"]))))
        for name, spec in config["rule-providers"].items()
    }
    rows = []
    if len(config["rules"]) != len(origins):
        raise RuntimeError("Active rules and their origins differ")
    for position, (raw, origin) in enumerate(zip(config["rules"], origins), 1):
        predicate, _, target = raw.removesuffix(",no-resolve").rpartition(",")
        row = {"position": position, "rule": raw, "target": target, **origin}
        match = PROVIDER.search(predicate)
        if match:
            provider = match[1]
            row["providerCount"], row["providerHash"] = providers[provider]
            if group_id := origin.get("groupId"):
                predicate = predicate.replace(provider, "group-" + group_id + "-" + provider.rsplit("-", 1)[-1])
        rows.append((predicate, row))
    return rows


def changes(before, after):
    def key(row):
        predicate, data = row
        return predicate, data["kind"]

    def exact(row):
        return (*key(row), row[1]["target"], row[1].get("providerHash"))

    matches = {}
    added = set(range(len(after)))
    removed = set(range(len(before)))
    for identity in (exact, key):
        indices = defaultdict(deque)
        for i in sorted(removed):
            indices[identity(before[i])].append(i)
        for j in sorted(added):
            candidates = indices[identity(after[j])]
            if candidates:
                i = candidates.popleft()
                matches[j] = i
                removed.remove(i)
                added.remove(j)

    # Longest increasing subsequence of matched positions is the unchanged relative order.
    ends, end_indices, predecessors = [], [], {}
    for j, i in sorted(matches.items()):
        rank = bisect_left(ends, i)
        predecessors[j] = end_indices[rank - 1] if rank else None
        if rank == len(ends):
            ends.append(i)
            end_indices.append(j)
        else:
            ends[rank], end_indices[rank] = i, j
    stable = set()
    j = end_indices[-1] if end_indices else None
    while j is not None:
        stable.add(j)
        j = predecessors[j]

    diff = [{"before": before[i][1], "after": None, "changes": ["removed"]} for i in sorted(removed)]
    for j, (_, row) in enumerate(after):
        old = before[matches[j]][1] if j in matches else None
        flags = []
        if old is None:
            flags.append("added")
        else:
            if old["target"] != row["target"]:
                flags.append("target")
            if old.get("providerHash") != row.get("providerHash"):
                flags.append("provider")
            if j not in stable:
                flags.append("moved")
        if flags:
            diff.append({"before": old, "after": row, "changes": flags})
    return diff

"""Persist draft and published Panel settings independently of the running core."""

import hashlib
import json
import secrets

from panel import rulesets, subscription_preview, subscriptions
from tools.rules import atomic_text


GROUP_ACTIONS = {"save-group", "delete-group", "move-group", "save-source", "delete-source", "move-source"}
OFFICIAL_URL = "https://github.com/MetaCubeX/meta-rules-dat"
DEFAULT_GROUP = "default-subscriptions"
LOCAL_GROUP = "local-nodes"


def encode(document):
    return json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(content):
    return hashlib.sha256(content.encode()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def initial_document(subscription_pool, overrides, validate_overrides):
    sources = []
    for entry in subscriptions.read_pool(subscription_pool, missing_ok=True):
        sources.append({"id": "legacy-" + digest(entry["name"])[:16], "legacyName": entry["name"],
                        "name": entry["name"], "url": entry["url"], "enabled": entry.get("enabled", True)})
    groups = [{"id": DEFAULT_GROUP, "name": "默认订阅", "enabled": True, "sources": sources}]
    accepted, review = [], []
    for rule in overrides:
        try:
            validate_overrides([rule])
        except ValueError:
            review.append(rule)
        else:
            accepted.append(rule)
    return {"subscriptions": groups, "rules": [], "localRules": accepted, "unappliedLocalRules": review}


def initial_state(document):
    return {"schema": 1, "revision": 1, "activeRevision": 0, "draft": document,
            "published": None, "candidates": [], "activeId": None,
            "preferredId": None, "officialRevision": None, "lastErrors": {}}


def rules_pending(state):
    published = state["published"]
    return published is not None and any(state["draft"][key] != published[key] for key in ("rules", "localRules"))


def revision_fields(state):
    revision = state["revision"]
    active = state["activeRevision"]
    return {"revision": revision, "activeRevision": active, "pending": revision != active, "rulesPending": rules_pending(state)}


def assert_revision(state, body):
    if type(body.get("revision")) is not int or body["revision"] != state["revision"]:
        raise RuntimeError("Panel settings changed; reload and try again")


def find(rows, value, label):
    item = next((row for row in rows if row["id"] == value), None)
    if item is None:
        raise ValueError(f"{label} not found")
    return item


def label(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80 or not value.isprintable():
        raise ValueError("name must contain 1–80 printable characters")
    return value.strip()


def bool_field(body, key, default):
    value = body.get(key, default)
    if type(value) is not bool:
        raise ValueError(f"{key} must be a boolean")
    return value


def new_id():
    return secrets.token_hex(10)


def move(rows, row, position):
    if type(position) is not int or not 0 <= position < len(rows):
        raise ValueError("position is outside the group")
    rows.remove(row)
    rows.insert(position, row)


def update_groups(draft, kind, body):
    groups = draft[kind]
    action = body["action"]
    if action == "save-group":
        group_id = body.get("groupId") or body.get("id")
        if group_id:
            group = find(groups, group_id, "group")
        else:
            if len(groups) >= 32:
                raise ValueError("too many groups")
            group = {"id": new_id(), "enabled": True, "sources": []}
            groups.append(group)
        group["name"] = label(body.get("name", group.get("name")))
        group["enabled"] = bool_field(body, "enabled", group["enabled"])
        if kind == "rules":
            target = body.get("target", group.get("target", "DIRECT"))
            if target not in ("DIRECT", "出口"):
                raise ValueError("rule group target must be DIRECT or 出口")
            group["target"] = target
        return
    group = find(groups, body.get("groupId") or body.get("id"), "group")
    if action == "delete-group":
        groups.remove(group)
        return
    if action == "move-group":
        move(groups, group, body.get("position"))
        return
    sources = group["sources"]
    source_id = body.get("id") or body.get("sourceId")
    if action == "save-source":
        if source_id:
            source = find(sources, source_id, "source")
        else:
            if sum(len(item["sources"]) for item in groups) >= 64:
                raise ValueError("too many sources")
            source = {"id": new_id(), "enabled": True}
            sources.append(source)
        source["name"] = label(body.get("name", source.get("name")))
        source["enabled"] = bool_field(body, "enabled", source["enabled"])
        url = body.get("url", source.get("url"))
        if kind == "rules":
            rulesets.https_source(url)
            behavior = body.get("behavior", source.get("behavior", "domain"))
            rule_format = body.get("format", source.get("format", "text"))
            if (behavior not in ("domain", "ipcidr") or rule_format not in ("text", "yaml", "mrs")):
                raise ValueError("use domain or ipcidr with text, yaml or mrs")
            source.update(behavior=behavior, format=rule_format)
        elif url != source.get("url"):
            if not isinstance(url, str) or len(url) > 8192:
                raise ValueError("unsupported subscription URL")
            subscriptions.checked_url(url)
        source["url"] = url
        return
    source = find(sources, source_id, "source")
    if action == "delete-source":
        sources.remove(source)
    elif action == "move-source":
        target_id = body.get("toGroupId", group["id"])
        if target_id == group["id"]:
            move(sources, source, body.get("position"))
        else:
            target = find(groups, target_id, "destination group")["sources"]
            position = body.get("position", len(target))
            if type(position) is not int or not 0 <= position <= len(target):
                raise ValueError("position is outside the destination group")
            sources.remove(source)
            target.insert(position, source)
    else:
        raise ValueError("unknown group action")


def source_cache(root, source):
    version = digest(encode([source["url"], source.get("behavior"), source.get("format")]))[:24]
    return root / f"{source['id']}-{version}"


def subscription_cache(base, legacy_cache, source):
    if not base.is_file() and source.get("legacyName"):
        return legacy_cache / subscriptions.cache_key({**source, "name": source["legacyName"]})
    return base


def listing(state, kind, cache, legacy_cache):
    snapshots = []
    for position, group in enumerate(state["draft"][kind]):
        sources = []
        for index, source in enumerate(group["sources"]):
            host = subscriptions.checked_url(source["url"], allow_file=True).hostname or "file"
            base = source_cache(cache, source)
            item = {key: source[key] for key in ("id", "name", "enabled", "behavior", "format") if key in source}
            item.update(position=index, host=host, cached=base.is_file(),
                        lastError=state["lastErrors"].get(source["id"]))
            if kind == "subscriptions":
                metadata = subscription_preview.metadata(base, subscription_cache(base, legacy_cache, source))
                item.update(subscriptionMetadata=metadata, cached=metadata["lastSuccessAt"] is not None)
            sources.append(item)
        snapshots.append({**group, "position": position, "sources": sources})
    result = {**revision_fields(state), "groups": snapshots}
    if kind == "rules":
        result.update(source=OFFICIAL_URL, officialRevision=state["officialRevision"],
                      localRules=state["draft"]["localRules"],
                      unappliedLocalRules=state["draft"]["unappliedLocalRules"])
    else:
        result["subscriptions"] = [source for group in snapshots for source in group["sources"]]
    return result


def write(path, state):
    atomic_text(path, encode(state))

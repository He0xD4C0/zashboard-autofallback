"""Stage subscriptions in pool order and reuse a validated source during an outage."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from panel.merge import _load_source
from panel.runtime import atomic_copy
from tools.rules import atomic_text

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
MUTATIONS = {"add", "edit", "delete", "enable", "disable", "apply"}


def checked_url(value, *, allow_file=False):
    if not isinstance(value, str) or not value or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError("unsupported subscription URL")
    try:
        parsed = urlsplit(value)
        if parsed.scheme in {"http", "https"} and parsed.hostname and parsed.port != 0:
            return parsed
        if allow_file and parsed.scheme == "file" and parsed.path:
            return parsed
    except ValueError:
        pass
    raise ValueError("unsupported subscription URL")


def read_pool(pool, *, missing_ok=False):
    try:
        doc = yaml.safe_load(pool.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if missing_ok:
            return []
        raise
    except yaml.YAMLError:
        raise ValueError("subscription pool is not valid YAML") from None
    entries = doc.get("subscriptions") if isinstance(doc, dict) else None
    if not isinstance(entries, list):
        raise ValueError("invalid subscription pool")
    seen = set()
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in seen:
            raise ValueError("invalid or duplicate subscription name")
        checked_url(entry.get("url"), allow_file=True)
        if type(entry.get("enabled", True)) is not bool:
            raise ValueError("subscription enabled must be a boolean")
        seen.add(name)
    return entries


def pending_marker(pool):
    return pool.with_name(".subscriptions-pending")


def cache_key(entry):
    return entry["name"] + "-" + hashlib.sha256(entry["url"].encode()).hexdigest() + ".yaml"


def listing(pool, cache):
    entries = read_pool(pool, missing_ok=True)
    return {
        "subscriptions": [{
            "name": entry["name"],
            "enabled": entry.get("enabled", True),
            "host": checked_url(entry["url"], allow_file=True).hostname or "file",
            "cached": (cache / cache_key(entry)).is_file(),
        } for entry in entries],
        "pending": pending_marker(pool).exists(),
    }


def checked_name(name):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("invalid subscription name")
    return name


def mutate(pool, cache, body):
    action, name = body["action"], checked_name(body.get("name"))
    entries = read_pool(pool, missing_ok=True)
    before = [cache_key(entry) for entry in entries if entry.get("enabled", True)]
    existing = next((entry for entry in entries if entry["name"] == name), None)
    if action == "add":
        if existing is not None:
            raise ValueError("subscription name already exists")
        url, enabled = body.get("url"), body.get("enabled", True)
        if type(enabled) is not bool:
            raise ValueError("subscription enabled must be a boolean")
        checked_url(url)
        entries.append({"name": name, "url": url, "enabled": enabled})
    elif existing is None:
        raise ValueError("subscription not found")
    elif action == "edit":
        url = body.get("url")
        checked_url(url)
        existing["url"] = url
    elif action == "delete":
        entries.remove(existing)
    else:
        existing["enabled"] = action == "enable"
    after = [cache_key(entry) for entry in entries if entry.get("enabled", True)]
    pool.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if before != after:
        pending_marker(pool).touch(0o600)
    atomic_text(pool, yaml.safe_dump({"subscriptions": entries}, allow_unicode=True, sort_keys=False))
    if action == "delete":
        (cache / cache_key(existing)).unlink(missing_ok=True)


def load_source(path, name):
    try:
        return _load_source(str(path), name)
    except (OSError, SystemExit, TypeError, UnicodeError, yaml.YAMLError):
        return None


def timestamp(seconds=None):
    value = datetime.now(timezone.utc) if seconds is None else datetime.fromtimestamp(seconds, timezone.utc)
    return value.isoformat()


def usage_headers(headers):
    status, usage = None, None
    for block in re.split(rb"\r?\n\r?\n", headers or b""):
        lines = block.splitlines()
        response = re.match(rb"HTTP/\S+\s+(\d{3})(?:\s|$)", lines[0]) if lines else None
        if response:
            status = int(response[1])
            usage = None
            for line in lines[1:]:
                name, _, value = line.partition(b":")
                if name.lower() == b"subscription-userinfo":
                    usage = value
    fields = {}
    for part in (usage or b"").split(b";"):
        key, _, value = part.strip().partition(b"=")
        field = {b"upload": "uploadBytes", b"download": "downloadBytes",
                 b"total": "totalBytes", b"expire": "expiresAt"}.get(key.strip().lower())
        if not field or not re.fullmatch(rb"[0-9]{1,16}", value.strip()):
            continue
        number = int(value)
        if field == "expiresAt":
            if 0 < number <= 253402300799:
                fields[field] = timestamp(number)
        elif number <= (1 << 53) - 1:
            fields[field] = number
    return status, fields or None


def read_metadata(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def cache_details(path):
    try:
        info = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    record = read_metadata(path.with_name(path.name + ".metadata.json"))
    if record.get("mtimeNs") != info.st_mtime_ns or not isinstance(record.get("lastSuccessAt"), str):
        return {"lastSuccessAt": timestamp(info.st_mtime), "usage": None, "usageRecorded": False}
    return {"lastSuccessAt": record["lastSuccessAt"], "usage": record.get("usage"),
            "usageRecorded": record.get("usageRecorded") is True}


def cache_download(source, destination, details):
    atomic_copy(source, destination)
    if details.get("lastSuccessAt"):
        record = {**details, "mtimeNs": destination.stat().st_mtime_ns}
        atomic_text(destination.with_name(destination.name + ".metadata.json"), json.dumps(record))


def download(entry, target, *, timeout=60, size_limit=None, details=None):
    command = ["curl", "-fsSL", "--proto", "=http,https,file", "--proto-redir", "=http,https",
               "-m", str(timeout), "-A", "clash-verge/v2.0.0", "-o", str(target)]
    if size_limit:
        command.extend(["--max-filesize", str(size_limit)])
    if details is not None:
        command.extend(["--dump-header", "-"])
    command.extend(["--", entry["url"]])
    issues = []
    options = {"stdout": subprocess.PIPE} if details is not None else {}
    for route in ([], ["--noproxy", "*"]):
        result = subprocess.run([command[0], *route, *command[1:]], stderr=subprocess.DEVNULL, **options)
        status, usage = usage_headers(result.stdout) if details is not None else (None, None)
        if result.returncode == 0:
            doc = load_source(target, entry["name"])
            if doc is not None:
                if details is not None:
                    details.update(lastSuccessAt=timestamp(), usage=usage, usageRecorded=True)
                return doc
            issues.append({"stage": "parse", "code": "invalid_source"})
        elif details is not None:
            code = {22: "http_error", 28: "timeout", 63: "too_large"}.get(result.returncode, "download_failed")
            issue = {"stage": "download", "code": code}
            if code == "http_error" and status is not None:
                issue["status"] = status
            issues.append(issue)
    target.unlink(missing_ok=True)
    if details is not None:
        priority = ("invalid_source", "too_large", "http_error", "timeout", "download_failed")
        details["issue"] = min(issues, key=lambda issue: priority.index(issue["code"]))
    return None


def preview_entry(pool, body):
    name = checked_name(body.get("name"))
    if "url" in body:
        checked_url(body["url"])
        return {"name": name, "url": body["url"]}
    for entry in read_pool(pool, missing_ok=True):
        if entry["name"] == name:
            return entry
    raise ValueError("subscription not found")


def stage(pool, cache, target, pending, max_age):
    entries = read_pool(pool)
    target.mkdir()
    pending.mkdir()
    degraded = False
    for entry in entries:
        if not entry.get("enabled", True):
            continue
        name = entry["name"]
        key = cache_key(entry)
        fresh = pending / key
        saved = cache / key
        output = target / f"{name}.yaml"
        if download(entry, fresh) is not None:
            shutil.copyfile(fresh, output)
            print(f"fetched {name}", file=sys.stderr)
        else:
            if not saved.exists() or time.time() - saved.stat().st_mtime > max_age or load_source(saved, name) is None:
                raise ValueError(f"{name}: unavailable and no fresh cache; keeping installed configuration")
            degraded = True
            shutil.copyfile(saved, output)
            print(f"degraded: {name}: reusing cached subscription", file=sys.stderr)
        print(output)
    (pending / "retained").write_text("\n".join(map(cache_key, entries)) + "\n", encoding="utf-8")
    return degraded


def main():
    pool, cache, target, pending = map(Path, sys.argv[1:])
    try:
        stage(pool, cache, target, pending, int(os.environ.get("SUBSCRIPTION_CACHE_MAX_AGE", "86400")))
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
        message = str(exc) if type(exc) is ValueError and "keeping installed configuration" in str(exc) else "could not stage subscription pool"
        print(f"failed: {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

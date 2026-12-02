"""Test subscription nodes in a temporary Mihomo process."""

import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode

import yaml

from panel import merge, runtime, subscriptions
from tools.rules import atomic_text

GROUP = "subscription-preview"
TIMEOUT_MS = 5000
BUILTIN_DIALERS = {"DIRECT", "REJECT", "REJECT-DROP", "COMPATIBLE", "PASS", "PASS-RULE"}
MESSAGES = {
    "invalid_request": "Invalid subscription preview request",
    "request_failed": "The Panel could not finish the subscription preview",
    "busy": "Another subscription preview is running",
    "shutdown": "Panel is shutting down",
    "timeout": "Subscription download timed out",
    "http_error": "Subscription server returned an HTTP error",
    "too_large": "Subscription response exceeded the size limit",
    "download_failed": "Could not download the subscription",
    "invalid_source": "The response did not contain a valid subscription",
    "core_unavailable": "Mihomo could not load the subscription nodes",
    "probe_unavailable": "The node probe service did not return a result",
}


class PreviewError(RuntimeError):
    def __init__(self, stage, code, status=None):
        super().__init__(MESSAGES[code])
        self.issue = {"stage": stage, "code": code}
        if status is not None:
            self.issue["status"] = status
        self.http_status = {
            "invalid_request": 400, "busy": 409, "shutdown": 409, "request_failed": 500, "timeout": 504,
        }.get(code, 502)
        self.response = {"error": str(self), "issue": self.issue, **attempt_time(time.monotonic())}


def attempt_time(started):
    return {"checkedAt": subscriptions.timestamp(), "elapsedMs": round((time.monotonic() - started) * 1000)}


def history_file(base, suffix):
    return base.with_name(base.name + "-" + suffix)


def cached_downloads(base, published):
    candidates = (history_file(base, "download.yaml"), published) if base is not None else (published,)
    cached = [(path, details) for path in candidates if path is not None
              and (details := subscriptions.cache_details(path)) is not None]
    return sorted(cached, key=lambda pair: pair[1]["lastSuccessAt"], reverse=True)


def metadata(base, published):
    cached = cached_downloads(base, published)
    history = subscriptions.read_metadata(history_file(base, "attempt.json"))
    return {
        **(cached[0][1] if cached else {"lastSuccessAt": None, "usage": None, "usageRecorded": False}),
        "lastPreview": history.get("lastPreview"), "lastAttempt": history.get("lastAttempt"),
    }


def record_attempt(base, attempt, result=None):
    path = history_file(base, "attempt.json")
    history = subscriptions.read_metadata(path)
    if result is not None:
        atomic_text(history_file(base, "result.json"), json.dumps(result, ensure_ascii=False))
        history["lastPreview"] = {
            "source": result["source"], "checkedAt": result["checkedAt"], "total": len(result["nodes"]),
            "reachable": sum(node["delayMs"] is not None for node in result["nodes"]),
        }
    history["lastAttempt"] = attempt
    atomic_text(path, json.dumps(history, ensure_ascii=False))


def resolve_dialers(proxies, aliases):
    dependencies = {}
    for proxy in proxies:
        dialer = proxy.get("dialer-proxy")
        if not isinstance(dialer, str) or not dialer:
            continue
        if dialer in aliases:
            proxy["dialer-proxy"] = aliases[dialer]
            dependencies[proxy["name"]] = proxy
        elif dialer not in BUILTIN_DIALERS:
            proxy["dialer-proxy"] = "REJECT"

    visited = set()
    for name in dependencies:
        chain = set()
        while name in dependencies and name not in visited:
            if name in chain:
                dependencies[name]["dialer-proxy"] = "REJECT"
                break
            chain.add(name)
            name = dependencies[name]["dialer-proxy"]
        visited.update(chain)


def preview(entry, cached_source, binary, *, cache_base=None):
    started = time.monotonic()
    try:
        result = preview_nodes(entry, cached_source, binary, cache_base)
    except PreviewError as error:
        timing = attempt_time(started)
        error.response.update(timing)
        if cache_base is not None:
            previous = subscriptions.read_metadata(history_file(cache_base, "result.json"))
            if previous:
                error.response["lastResult"] = previous
            record_attempt(cache_base, {"status": "error", "issue": error.issue, **timing})
        raise
    result.update(attempt_time(started))
    if cache_base is not None:
        attempt = {"status": "ok", **{key: result[key] for key in ("source", "checkedAt", "elapsedMs")}}
        if "warning" in result:
            attempt["issue"] = result["warning"]
        record_attempt(cache_base, attempt, result)
    return result


def preview_nodes(entry, cached_source, binary, cache_base):
    with tempfile.TemporaryDirectory(prefix="mihomo-subscription-") as directory:
        home = Path(directory)
        fresh = home / "source.yaml"
        details = {}
        try:
            doc = subscriptions.download(entry, fresh, timeout=12, size_limit=8 * 1024 * 1024, details=details)
        except OSError:
            doc = None
        source = "fresh"
        warning = None
        if doc is None:
            warning = details.get("issue", {"stage": "download", "code": "download_failed"})
            for path, cached in cached_downloads(cache_base, cached_source):
                doc = subscriptions.load_source(path, entry["name"])
                if doc is not None:
                    source, details = "cache", cached
                    break
        if doc is None:
            raise PreviewError(**warning)
        if cache_base is not None and source == "fresh":
            subscriptions.cache_download(fresh, history_file(cache_base, "download.yaml"), details)
        nodes = []
        proxies = []
        aliases = {}
        for proxy in doc["proxies"]:
            if not isinstance(proxy, dict) or not proxy.get("name"):
                continue
            name = str(proxy["name"])
            if merge.INFO_NODE.search(name):
                continue
            kind = proxy.get("type")
            label = " ".join(name.split())[:256] if "://" not in name else ""
            nodes.append({"name": label or f"Node {len(nodes) + 1}",
                          "type": kind if isinstance(kind, str) and re.fullmatch(r"[A-Za-z0-9-]{1,32}", kind) else "",
                          "delayMs": None})
            alias = f"preview-node-{len(proxies)}"
            aliases.setdefault(name, alias)
            proxies.append({**proxy, "name": alias})
        if proxies:
            if binary is None:
                raise PreviewError("startup", "core_unavailable")
            resolve_dialers(proxies, aliases)
            core = home / "core"
            core.mkdir()
            try:
                delays = test_nodes(core, binary, proxies)
            except (OSError, ValueError, yaml.YAMLError):
                raise PreviewError("startup", "core_unavailable") from None
            for proxy, node in zip(proxies, nodes):
                node["delayMs"] = delays.get(proxy["name"])
        return {"name": entry["name"], "source": source, "nodes": nodes,
                "sourceCheckedAt": details.get("lastSuccessAt"), "usage": details.get("usage"),
                "usageRecorded": details.get("usageRecorded") is True,
                **({"warning": warning} if warning else {})}


def providers_initialized(snapshot, names):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("providers"), dict):
        return False
    for name in names:
        provider = snapshot["providers"].get(name)
        updated = provider.get("updatedAt") if isinstance(provider, dict) else None
        if not isinstance(updated, str) or not updated or updated.startswith("0001-"):
            return False
    return True


def test_nodes(home, binary, proxies):
    secret = secrets.token_hex(32)
    providers = {}
    dialers = {p["dialer-proxy"] for p in proxies if isinstance(p.get("dialer-proxy"), str)}
    groups = []
    # Each provider is loaded independently. Invalid nodes stay in the response but don't block other probes.
    for index, proxy in enumerate(proxies):
        provider = f"preview-source-{index}"
        path = f"{provider}.yaml"
        (home / path).write_text(yaml.safe_dump({"proxies": [proxy]}), encoding="utf-8")
        providers[provider] = {"type": "file", "path": path}
        if proxy["name"] in dialers:
            groups.append({"name": proxy["name"], "type": "select", "use": [provider], "empty-fallback": "REJECT"})
    groups.append({"name": GROUP, "type": "select", "use": list(providers), "empty-fallback": "REJECT"})
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{listener.getsockname()[1]}"
        path = home / "config.yaml"
        path.write_text(yaml.safe_dump({
            "mode": "rule", "log-level": "warning", "unified-delay": True, "tcp-concurrent": True,
            "external-controller": address, "secret": secret,
            "proxy-providers": providers, "proxy-groups": groups,
            "rules": ["MATCH,REJECT"],
        }), encoding="utf-8")
    env = {**os.environ, "SAFE_PATHS": "", "SKIP_SAFE_PATH_CHECK": "false"}
    process = None
    api = f"http://{address}"
    stage = "startup"
    try:
        process = subprocess.Popen(runtime.kernel(binary, home, path), env=env, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        runtime.wait_ready(process, api, timeout=8, secret=secret)
        # The version endpoint can answer before the provider catalog is registered.
        # Invalid files still receive an updatedAt after Mihomo attempts to read them.
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and process.poll() is None:
            try:
                snapshot = runtime.controller("/providers/proxies", api, timeout=1, secret=secret)
                if providers_initialized(snapshot, providers):
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        else:
            raise PreviewError("startup", "core_unavailable")
        stage = "probe"
        query = urlencode({"url": merge.HEALTH_URL, "timeout": TIMEOUT_MS, "expected": "204"})
        try:
            delays = runtime.controller(f"/group/{GROUP}/delay?{query}", api, timeout=8, secret=secret)
        except HTTPError as exc:
            if exc.code != 504:
                raise
            exc.close()
            return {}
        current = runtime.controller("/providers/proxies", api, secret=secret)["providers"]
        # The group reports HTTP responses even when they miss the expected status.
        return {proxy["name"]: delays[proxy["name"]]
                for name in providers for proxy in current[name].get("proxies") or []
                if proxy["name"] in delays
                and (proxy.get("extra") or {}).get(merge.HEALTH_URL, {}).get("alive") is True}
    except PreviewError:
        raise
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
        raise PreviewError(stage, "core_unavailable" if stage == "startup" else "probe_unavailable") from None
    finally:
        runtime.terminate(process, timeout=3)

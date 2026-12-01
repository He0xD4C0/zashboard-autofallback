"""Test subscription nodes in a temporary Mihomo process."""

import os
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

GROUP = "subscription-preview"
TIMEOUT_MS = 5000
BUILTIN_DIALERS = {"DIRECT", "REJECT", "REJECT-DROP", "COMPATIBLE", "PASS", "PASS-RULE"}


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


def preview(entry, cached_source, binary):
    with tempfile.TemporaryDirectory(prefix="mihomo-subscription-") as directory:
        home = Path(directory)
        doc = subscriptions.download(entry, home / "source.yaml", timeout=12, size_limit=8 * 1024 * 1024)
        source = "fresh"
        if doc is None and cached_source is not None:
            doc = subscriptions.load_source(cached_source, entry["name"])
            source = "cache"
        if doc is None:
            raise RuntimeError("could not download a valid subscription")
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
            nodes.append({"name": name, "type": kind if isinstance(kind, str) else "", "delayMs": None})
            alias = f"preview-node-{len(proxies)}"
            aliases.setdefault(name, alias)
            proxies.append({**proxy, "name": alias})
        if proxies:
            resolve_dialers(proxies, aliases)
            core = home / "core"
            core.mkdir()
            delays = test_nodes(core, binary, proxies)
            for proxy, node in zip(proxies, nodes):
                node["delayMs"] = delays.get(proxy["name"])
        return {"name": entry["name"], "source": source, "nodes": nodes}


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
    process = subprocess.Popen(runtime.kernel(binary, home, path), env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    api = f"http://{address}"
    try:
        try:
            runtime.wait_ready(process, api, timeout=8, secret=secret)
        except RuntimeError as exc:
            raise RuntimeError("Mihomo could not start with the subscription nodes") from exc
        # The controller may answer while Mihomo is still reading the individual provider files.
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and process.poll() is None:
            current = runtime.controller("/providers/proxies", api, secret=secret)["providers"]
            if all(not current.get(name, {}).get("updatedAt", "0001-").startswith("0001-") for name in providers):
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Mihomo did not finish loading the subscription nodes")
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
    finally:
        runtime.terminate(process, timeout=3)

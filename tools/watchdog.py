#!/usr/bin/env python3
"""Record the active routes and health results reported by Mihomo."""

import json
import os
import urllib.request
from datetime import datetime, timezone

import yaml

CONFIG = os.environ.get(
    "MIHOMO_CONFIG",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "artifacts", "config.yaml"),
)
API = os.environ.get("MIHOMO_API", "http://127.0.0.1:9090").rstrip("/")
RUN_LOG = os.environ.get("RUN_LOG", "/data/run.log")
GROUP_TYPES = {"Fallback", "URLTest"}
REJECT_PROXIES = {"REJECT", "REJECT-DROP"}


def secret() -> str:
    if os.environ.get("MIHOMO_SECRET"):
        return os.environ["MIHOMO_SECRET"]
    with open(CONFIG, encoding="utf-8") as fh:
        return str((yaml.safe_load(fh) or {}).get("secret") or "")


def read_proxies():
    request = urllib.request.Request(API + "/proxies", headers={"Authorization": "Bearer " + secret()})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=10) as response:
        return json.load(response)["proxies"]


def journal(entry: dict) -> None:
    entry.update(
        ts=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        phase="watchdog",
        source="mihomo",
    )
    line = json.dumps(entry, ensure_ascii=False)
    print("  " + line, flush=True)
    try:
        with open(RUN_LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def previous_routes():
    routes = {}
    try:
        with open(RUN_LOG, "rb") as stream:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - 65536))
            for line in stream:
                try:
                    entry = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if (isinstance(entry, dict) and entry.get("phase") == "watchdog"
                        and entry.get("source") == "mihomo" and entry.get("node") and entry.get("group")):
                    routes[entry["group"]] = entry["node"]
    except OSError:
        pass
    return routes


def probe_alive(proxy, url):
    sample = (proxy.get("extra") or {}).get(url) or {}
    alive = sample.get("alive")
    return alive if isinstance(alive, bool) else None


def main() -> int:
    try:
        proxies = read_proxies()
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
        journal({"status": "group-unreadable", "detail": str(exc)[:80]})
        return 0

    previous = previous_routes()
    groups = {name: group for name, group in proxies.items() if group.get("type") in GROUP_TYPES}
    problems = 0
    for name, group in groups.items():
        node = group.get("now")
        if not node:
            journal({"group": name, "status": "group-unreadable"})
            problems += 1
            continue

        url = group.get("testUrl")
        alive = probe_alive(proxies.get(node, {}), url)
        entry = {"group": name, "node": node, "status": "unmeasured"}
        if alive is not None:
            entry.update(ok=int(alive), targets=1, status="healthy" if alive else "degraded")
        if node in REJECT_PROXIES:
            entry["status"] = "degraded"
        if entry["status"] == "degraded":
            problems += 1

        prior = previous.get(name)
        if prior and prior != node:
            entry.update(action="selection-changed", previous=prior, selected=node)
            # This is the observed probe result at sampling time. The controller
            # does not report why, or at what time, the route changed.
            prior_alive = probe_alive(proxies.get(prior, {}), url)
            if prior_alive is not None:
                entry["previousProbeAlive"] = prior_alive
        journal(entry)

    journal({"status": "summary", "groups": len(groups), "problems": problems})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

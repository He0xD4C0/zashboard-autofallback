"""Own the managed core process and serialize mutations of its persistent state."""

from __future__ import annotations

import fcntl
import hmac
import json
import logging
import os
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import nullcontext
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from panel import managed_nodes, managed_store, merge, releases, rulesets, subscription_preview, subscriptions
from panel.runtime import (
    API, ARTIFACTS, CACHE, CONFIG, DATA, DIAGNOSTICS, MANAGER_PORT, PROBE_CONFIG, PROBE_DIR,
    RUNTIME, atomic_copy, kernel, terminate, wait_ready,
)
from tools.rules import atomic_text, read_config, required_rules

LOG = logging.getLogger("panel")
RULE_TASKS = {"rules", "local-rules", "official-rules"}
PUBLIC = {"start", "stop", "restart", "upgrade", "rollback"} | RULE_TASKS
TASKS = {"refresh", "score", "purity", "validate", "watchdog"}
MANAGED_NODE_PROBE = "managed-probe-node"
MANAGED_JOBS = {"apply", "preview-rules", "managed-select", "managed-probe", MANAGED_NODE_PROBE}


def mixed_port_publication():
    try:
        address = ip_address(os.environ.get("PANEL_MIXED_PUBLISH_ADDRESS", ""))
        port = int(os.environ.get("PANEL_MIXED_PUBLISH_PORT", ""))
    except ValueError:
        return None
    if not 1 <= port <= 65535:
        return None
    return {"address": str(address), "port": port, "loopback": address.is_loopback,
            "wildcard": address.is_unspecified}


@dataclass
class Job:
    action: str
    version: str = ""
    skip_score: bool = False
    url: str = ""
    status: str = "running"
    message: str = ""
    local_rules: list[str] | None = None
    payload: dict | None = None
    result: dict | None = None


class CoreManager:
    def __init__(self):
        self.state_file = RUNTIME / "state.json"
        self.state = {"desired": "running", "current": None, "previous": None}
        if self.state_file.is_file():
            self.state.update(json.loads(self.state_file.read_text()))
        self.cache_backup = RUNTIME / "switch-cache.db"
        self.switch_marker = RUNTIME / "switch.json"
        self.subscription_pool = DATA / "secrets/subscriptions.yaml"
        self.subscription_cache = DATA / "subscription-cache"
        self.recover_switch()
        self.secret = os.environ["MIHOMO_SECRET"]
        if not self.secret:
            raise ValueError("MIHOMO_SECRET must be set")
        merge.seed_startup_template(DATA)
        self.settings_file = DATA / "panel/settings.json"
        if not self.settings_file.exists():
            atomic_text(self.settings_file, json.dumps({"autoFallback": True}))
        settings = json.loads(self.settings_file.read_text())
        if not isinstance(settings, dict) or type(settings.get("autoFallback")) is not bool:
            raise ValueError("Panel settings must contain an autoFallback boolean")
        self.settings = settings
        self.watchdog_interval = max(1, int(os.environ.get("WATCHDOG_INTERVAL", managed_nodes.HEALTH_INTERVAL_SECONDS)))
        self.managed = None
        if os.environ.get("PANEL_MANAGED_SINGLE_NODE") == "1":
            from panel.control_plane import ManagedControl
            if "fallbackIntervalSeconds" in settings:
                self.watchdog_interval = managed_nodes.validate_interval(settings["fallbackIntervalSeconds"])
            self.managed = ManagedControl(self.subscription_pool, self.subscription_cache, self.secret,
                                          self.watchdog_interval)
        self.initial = os.environ.get("MIHOMO_INITIAL_VERSION", "v1.19.33")
        self.core = None
        self.phase = "stopped" if self.state["desired"] == "stopped" else "starting"
        self.message = ""
        self.lock = threading.RLock()
        self.preview_lock = threading.Lock()
        self.shutting_down = threading.Event()
        self.jobs = {}
        self.active = None
        self.pending_lifecycle = None
        self.worker = None
        self.child = None
        self.watchdog = None
        self.retry = 0
        self.next_start = 0
        self.next_refresh = float("inf")
        self.next_watchdog = float("inf")
        self.refresh_interval = max(1, int(os.environ.get("REFRESH_INTERVAL", "21600")))

    def store(self, **changes):
        with self.lock:
            state = {**self.state, **changes}
            atomic_text(self.state_file, json.dumps(state))
            self.state = state

    def recover_switch(self):
        if self.switch_marker.is_file():
            switch = json.loads(self.switch_marker.read_text())
            if self.state["current"] != switch["target"]:
                if switch["hasCache"]:
                    atomic_copy(self.cache_backup, CACHE / "cache.db")
                else:
                    (CACHE / "cache.db").unlink(missing_ok=True)
            self.switch_marker.unlink()
        self.cache_backup.unlink(missing_ok=True)

    def backup_cache(self, target):
        cache = CACHE / "cache.db"
        exists = cache.is_file()
        if exists:
            atomic_copy(cache, self.cache_backup)
        atomic_text(self.switch_marker, json.dumps({"target": target, "hasCache": exists}))

    def snapshot(self, identifier=None):
        with self.lock:
            result = {**self.state, "status": self.phase, "message": self.message,
                      "busy": self.active is not None, "autoFallback": self.settings["autoFallback"]}
            if publication := mixed_port_publication():
                result["mixedPortPublication"] = publication
            if self.managed:
                result.update(self.managed.revisions(), fallbackIntervalSeconds=self.watchdog_interval,
                              nodeSelectionBusy=self.selecting_node())
                active_job = self.jobs.get(self.active)
                if active_job and active_job.action == MANAGED_NODE_PROBE:
                    result["activeProbe"] = {"scope": "node", "id": active_job.payload["id"]}
                elif active_job and active_job.action in {"managed-probe", "watchdog"}:
                    result["activeProbe"] = {"scope": "pool", "scheduled": active_job.payload is None}
            if identifier is not None:
                job = self.jobs.get(identifier)
                if job is None:
                    raise KeyError(identifier)
                result["job"] = {"id": identifier, "action": job.action, "status": job.status,
                                 "message": job.message}
                if job.status == "ok" and job.result is not None:
                    result["job"]["result"] = job.result
            return result

    def selection_request(self, path, method, body=None, origin=None):
        headers = {"Authorization": f"Bearer {self.secret}", "Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        request = Request(API + path, data=body, headers=headers, method=method)
        opener = build_opener(ProxyHandler({}))
        with (RUNTIME / ".controller.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Mihomo is reloading its configuration") from exc
            try:
                response = opener.open(request, timeout=10)
            except HTTPError as exc:
                response = exc
            with response:
                return response.code, response.headers, response.read()

    def clear_exit_pin(self):
        code, _, _ = self.selection_request("/proxies/" + quote(merge.EXIT_GROUP, safe=""), "DELETE")
        if code != 204:
            raise RuntimeError(f"could not clear the fixed exit (HTTP {code})")

    def selecting_node(self):
        return self.active is not None and self.jobs[self.active].action == "managed-select"

    def save_settings(self, **changes):
        settings = {**self.settings, **changes}
        atomic_text(self.settings_file, json.dumps(settings))
        self.settings = settings

    def set_auto_fallback(self, enabled):
        with self.lock:
            if self.settings["autoFallback"] == enabled:
                return
            if self.managed and self.selecting_node():
                raise RuntimeError("wait for the current node selection")
            if enabled and self.phase == "running" and not self.managed:
                self.clear_exit_pin()
            # A health round reads the mode under this same lock, after its probes complete.
            with self.managed.lock if self.managed else nullcontext():
                self.save_settings(autoFallback=enabled)

    def set_fallback_interval(self, seconds):
        seconds = managed_nodes.validate_interval(seconds)
        with self.lock, self.managed.lock:
            if self.settings.get("fallbackIntervalSeconds") == seconds:
                return
            self.save_settings(fallbackIntervalSeconds=seconds)
            self.watchdog_interval = self.managed.health.interval_seconds = seconds
            if self.phase == "running":
                self.next_watchdog = time.monotonic() + seconds

    def node_status(self):
        with self.lock:
            return self.managed.nodes(self.settings["autoFallback"])

    def manual_selection(self, path, method, body, origin):
        with self.lock:
            if self.managed:
                raise RuntimeError("select a node through the Panel node pool")
            if self.settings["autoFallback"]:
                raise RuntimeError("manual selection is locked while automatic fallback is enabled")
            return self.selection_request(path, method, body, origin)

    def submit(self, action, version="", skip_score=False, url="", local_rules=None, payload=None):
        if self.managed and action in RULE_TASKS:
            raise RuntimeError("edit routing sources under Panel Rules and apply the draft")
        if action == "upgrade" and (not isinstance(version, str) or not releases.TAG.fullmatch(version)):
            raise ValueError("enter an official release tag such as v1.19.33")
        if action == "rules":
            rulesets.https_source(url)
        if action == "local-rules":
            local_rules = rulesets.validate_local_rules(local_rules)
        with self.lock:
            if self.shutting_down.is_set():
                raise RuntimeError("Panel is shutting down")
            if self.active is not None and not (
                action in PUBLIC and self.jobs[self.active].action in TASKS and self.pending_lifecycle is None
            ):
                raise RuntimeError("another Panel operation is running")
            if action in ((TASKS - {"validate"}) | RULE_TASKS | MANAGED_JOBS) and self.phase != "running":
                raise RuntimeError("Mihomo must be running for this task")
            if action == "apply":
                self.managed.check_rule_preview(releases.executable(self.state["current"]), payload or {})
            if action == "preview-rules":
                managed_store.assert_revision(self.managed.state, payload or {})
            identifier = secrets.token_hex(8)
            self.jobs[identifier] = Job(action, version, skip_score, url, local_rules=local_rules, payload=payload)
            if len(self.jobs) > 64:
                self.jobs.pop(next(iter(self.jobs)))
            if self.active is not None:
                self.pending_lifecycle = identifier
                if self.child is not None:
                    self.interrupt_job()
            else:
                self.launch(identifier)
            return identifier

    def subscription_status(self):
        if self.managed:
            return self.managed.listing("subscriptions")
        with self.lock:
            return subscriptions.listing(self.subscription_pool, self.subscription_cache)

    def preview_subscription(self, body):
        with self.lock:
            version = self.state["current"]
            if self.shutting_down.is_set():
                raise subscription_preview.PreviewError("request", "shutdown")
            try:
                if self.managed:
                    entry, cache, base = self.managed.preview_entry(body)
                else:
                    entry = subscriptions.preview_entry(self.subscription_pool, body)
                    cache = self.subscription_cache / subscriptions.cache_key(entry) if "url" not in body else None
                    base = None
            except ValueError:
                raise subscription_preview.PreviewError("request", "invalid_request") from None
        if not self.preview_lock.acquire(blocking=False):
            raise subscription_preview.PreviewError("request", "busy")
        try:
            binary = releases.executable(version) if version else None
            options = {"cache_base": base} if base is not None else {}
            return subscription_preview.preview(entry, cache, binary, **options)
        finally:
            self.preview_lock.release()

    def update_subscriptions(self, body):
        with self.lock:
            if self.shutting_down.is_set():
                raise RuntimeError("Panel is shutting down")
            if self.active is not None:
                raise RuntimeError("another Panel operation is running")
            if body["action"] != "apply":
                subscriptions.mutate(self.subscription_pool, self.subscription_cache, body)
            if subscriptions.pending_marker(self.subscription_pool).exists():
                self.next_start = 0
                if self.phase == "running":
                    return self.submit("refresh", skip_score=True)
            return None

    def edit_managed(self, kind, body):
        with self.lock:
            if self.shutting_down.is_set() or (self.active and self.jobs[self.active].action in {"apply", "refresh", "start"}):
                raise RuntimeError("another Panel operation is running")
            self.managed.edit(kind, body)

    def node_request(self, body):
        with self.lock:
            managed_store.assert_revision(self.managed.state, body)
            action = body["action"]
            if action == "mode":
                enabled = managed_store.bool_field(body, "enabled", self.settings["autoFallback"])
                self.set_auto_fallback(enabled)
                return None
            if action == "interval":
                self.set_fallback_interval(body.get("seconds"))
                return None
            if action == "probe" and "id" not in body:
                return self.submit("managed-probe", payload=body)
            if action == "select" and self.settings["autoFallback"]:
                raise RuntimeError("manual selection is locked while automatic fallback is enabled")
            node_id = body.get("id")
            if not isinstance(node_id, str) or managed_nodes.find_node(self.managed.pool(), node_id) is None:
                raise ValueError("node not found")
            if action == "probe":
                return self.submit(MANAGED_NODE_PROBE, payload=body)
            if "rollbackOf" in body:
                self.managed.check_rollback(body["rollbackOf"], node_id)
            managed_store.bool_field(body, "disconnect", False)
            return self.submit("managed-select", payload=body)

    def interrupt_job(self):
        try:
            os.killpg(self.child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

    def launch(self, identifier):
        self.active = identifier
        job = self.jobs[identifier]
        if self.managed and job.action in {"managed-probe", "watchdog"}:
            self.next_watchdog = time.monotonic() + self.watchdog_interval
        self.worker = threading.Thread(target=self.run_job, args=(identifier,), daemon=True)
        self.worker.start()

    def run_job(self, identifier):
        job = self.jobs[identifier]
        try:
            if self.managed and job.action in MANAGED_JOBS | {"refresh", "watchdog"}:
                self.execute_managed(job)
            elif job.action in TASKS | RULE_TASKS:
                self.execute_task(job)
            else:
                self.lifecycle(job)
        except Exception as exc:
            message = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
            LOG.warning("%s failed: %s", job.action, message)
            with self.lock:
                job.status, job.message = "failed", message
                if job.action in PUBLIC:
                    self.message = message
                    if self.core is None and self.state["desired"] == "running":
                        self.phase = "failed"
                        self.retry = min(self.retry + 1, 6)
                        self.next_start = time.monotonic() + min(60, 2**self.retry)
        else:
            with self.lock:
                job.status = "ok"
                if job.action in PUBLIC:
                    self.message = ""
        finally:
            with self.lock:
                if job.action == "refresh":
                    interval = self.refresh_interval
                    if subscriptions.pending_marker(self.subscription_pool).exists():
                        interval = min(interval, self.watchdog_interval)
                    self.next_refresh = time.monotonic() + interval
                if not self.managed and job.action == "watchdog" and not (job.payload or {}).get("id"):
                    self.next_watchdog = time.monotonic() + self.watchdog_interval
                self.active = None
                if self.pending_lifecycle is not None and not self.shutting_down.is_set():
                    identifier, self.pending_lifecycle = self.pending_lifecycle, None
                    self.launch(identifier)

    def spawn(self, command, **kwargs):
        with self.lock:
            if self.shutting_down.is_set():
                raise RuntimeError("Panel is shutting down")
            return subprocess.Popen(command, **kwargs)

    def task_env(self, binary):
        return {
            **os.environ, "MIHOMO_BINARY": str(binary), "DIAGNOSTICS_DIR": str(DIAGNOSTICS),
            "MIHOMO_RULESET": str(rulesets.ACTIVE),
        }

    def wait_task(self, name, binary, *flags, url="", local_rules=None):
        payload = tempfile.TemporaryFile(mode="w+t", encoding="utf-8") if local_rules is not None else nullcontext()
        with payload as stdin, self.lock:
            if self.pending_lifecycle is not None:
                raise RuntimeError("task interrupted by a lifecycle operation")
            env = self.task_env(binary)
            if name == "rules":
                env["PANEL_RULESET_SOURCE"] = url
            if stdin is not None:
                json.dump(local_rules, stdin, ensure_ascii=False)
                stdin.seek(0)
            self.child = self.spawn([sys.executable, "-m", "panel.jobs", name, *flags],
                                    env=env, stdin=stdin, start_new_session=True)
            child = self.child
        try:
            while True:
                try:
                    return child.wait(timeout=0.3)
                except subprocess.TimeoutExpired:
                    if self.shutting_down.is_set() or self.pending_lifecycle is not None:
                        terminate(child, group=True, timeout=3)
                        raise RuntimeError("task interrupted by a lifecycle operation")
        finally:
            if child.returncode:
                terminate(child, group=True)
            with self.lock:
                self.child = None

    def execute_task(self, job):
        version = self.state["current"]
        if not version:
            raise RuntimeError("Mihomo has no installed version")
        flags = []
        if job.action == "refresh" and job.skip_score:
            flags.append("--skip-score")
        if job.action == "validate" and self.phase == "running":
            flags.append("--live")
        options = {"local_rules": job.local_rules} if job.action == "local-rules" else {}
        if self.wait_task(job.action, releases.executable(version), *flags, url=job.url, **options):
            raise RuntimeError(f"{job.action} failed; see Panel logs")

    def execute_managed(self, job):
        binary = releases.executable(self.state["current"])
        if job.action == "preview-rules":
            job.result = self.managed.preview_rules(binary, job.payload["revision"])
        elif job.action == "apply":
            with self.managed.apply_preview(binary, job.payload) as preview:
                self.managed.activate(binary, revision=job.payload["revision"], preview=preview)
        elif job.action == "refresh":
            self.managed.activate(binary)
            if not job.skip_score:
                if os.environ.get("PURITY_ENABLED", "1") == "1" and self.wait_task("purity", binary):
                    LOG.warning("Purity probe unavailable; scoring continues")
                if self.wait_task("score", binary):
                    LOG.warning("Candidate scoring unavailable; using the last scores")
        elif job.action == "managed-select":
            node = managed_nodes.find_node(self.managed.pool(), job.payload["id"])
            if node is None:
                raise RuntimeError("candidate was removed")
            if self.settings["autoFallback"]:
                raise RuntimeError("manual selection is locked while automatic fallback is enabled")
            rollback_of = job.payload.get("rollbackOf")
            if rollback_of is None and node.id != self.managed.state["activeId"]:
                self.managed.require_healthy(binary, node)
            job.message = self.managed.switch(binary, node, preferred=True, disconnect=job.payload.get("disconnect", False),
                                              rollback_of=rollback_of) or ""
        elif job.action == MANAGED_NODE_PROBE:
            self.managed.probe_one(binary, job.payload["id"])
        else:
            try:
                reason = self.managed.health_check(binary, lambda: self.settings["autoFallback"])
                if reason:
                    job.message = reason
                    LOG.info("Panel selected a new active exit (%s)", reason)
            finally:
                if self.wait_task("watchdog", binary):
                    LOG.warning("Managed route diagnostics unavailable")

    def stop_children(self):
        with self.lock:
            core, watchdog = self.core, self.watchdog
            self.core = self.watchdog = None
        terminate(watchdog, group=True)
        terminate(core)

    def start_core(self, binary, version):
        expected = required_rules(read_config(CONFIG))
        core = self.spawn(kernel(binary, CACHE, CONFIG))
        with self.lock:
            self.core = core
        try:
            wait_ready(core, expected_rules=expected)
            with self.lock:
                if self.shutting_down.is_set():
                    raise RuntimeError("Panel is shutting down")
                if self.settings["autoFallback"] and not self.managed:
                    self.clear_exit_pin()
                self.phase = "running"
                self.retry = 0
                self.next_refresh = time.monotonic() + (self.refresh_interval if self.managed else min(30, self.refresh_interval))
                self.next_watchdog = time.monotonic() + min(30, self.watchdog_interval)
        except Exception:
            terminate(core)
            with self.lock:
                self.core = None
            raise
        LOG.info("Mihomo %s is ready", version)

    def start(self):
        self.store(desired="running")
        with self.lock:
            if self.core is not None and self.core.poll() is None:
                return
            self.phase = "starting"
        tag = self.state["current"] or self.initial
        binary = releases.install(tag)
        if not self.managed or not CONFIG.is_file():
            if self.wait_task("bootstrap", binary):
                raise RuntimeError("could not prepare Mihomo configuration; see Panel logs")
        if self.managed:
            for path in (ARTIFACTS, CACHE, PROBE_DIR):
                path.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.managed.activate(binary, initial=True)
        self.start_core(binary, tag)
        if self.state["current"] is None:
            self.store(current=tag)

    def switch(self, tag):
        current = self.state["current"]
        if current == tag:
            return
        binary = releases.install(tag)
        if current is None:
            if self.wait_task("bootstrap", binary):
                raise RuntimeError("could not prepare Mihomo configuration; see Panel logs")
        elif self.wait_task("preflight", binary):
            raise RuntimeError(f"{tag} rejected the installed configuration; see Panel logs")
        if self.state["desired"] == "stopped":
            self.store(current=tag, previous=current)
            return

        with self.lock:
            self.phase = "starting"
        self.stop_children()
        try:
            self.backup_cache(tag)
            self.start_core(binary, tag)
            self.store(current=tag, previous=current)
        except Exception as exc:
            self.stop_children()
            self.recover_switch()
            if current and not self.shutting_down.is_set():
                self.start_core(releases.executable(current), current)
                raise RuntimeError(f"{tag} failed readiness; restored {current}") from exc
            raise
        self.recover_switch()

    def lifecycle(self, job):
        if job.action == "stop":
            self.store(desired="stopped")
            with self.lock:
                self.phase = "stopping"
            self.stop_children()
            with self.lock:
                self.phase = "stopped"
        elif job.action == "start":
            self.start()
        elif job.action == "restart":
            with self.lock:
                self.phase = "starting"
            self.stop_children()
            self.start()
        elif job.action == "upgrade":
            self.switch(job.version)
        elif job.action == "rollback":
            previous = self.state["previous"]
            if not previous:
                raise RuntimeError("there is no previous Mihomo version")
            self.switch(previous)

    def tick(self):
        with self.lock:
            now = time.monotonic()
            if self.watchdog is not None and self.watchdog.poll() is not None:
                self.watchdog = None
            if self.active and self.jobs[self.active].action in PUBLIC:
                return
            if self.core and self.core.poll() is not None:
                self.core = None
                self.phase = "failed"
                self.message = "Mihomo exited unexpectedly"
                LOG.warning(self.message)
                if self.child is not None:
                    self.interrupt_job()
                if self.watchdog is not None:
                    try:
                        os.killpg(self.watchdog.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                self.next_start = now + 2
            if self.phase != "running":
                if self.active is None and self.state["desired"] == "running" and now >= self.next_start:
                    self.submit("start")
                return
            if self.managed:
                if self.active is None and now >= self.next_watchdog:
                    self.submit("managed-probe")
                elif self.active is None and now >= self.next_refresh:
                    self.submit("refresh")
                return
            if self.watchdog is None and now >= self.next_watchdog and (
                self.active is None or self.jobs[self.active].action != "watchdog"
            ):
                binary = releases.executable(self.state["current"])
                self.watchdog = self.spawn([sys.executable, "-m", "panel.jobs", "watchdog"],
                                           env=self.task_env(binary), start_new_session=True)
                self.next_watchdog = now + self.watchdog_interval
            if self.active is None and now >= self.next_refresh:
                pending = subscriptions.pending_marker(self.subscription_pool).exists()
                self.submit("refresh", skip_score=pending)

    def close(self):
        self.shutting_down.set()
        with self.lock:
            child = self.child
        terminate(child, group=True, timeout=3)
        self.stop_children()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def send_json(self, status, content):
        self.send_bytes(status, json.dumps(content).encode())

    def send_bytes(self, status, content, upstream=None):
        self.send_response(status)
        if upstream:
            for name in ("Content-Type", "Access-Control-Allow-Origin", "Access-Control-Allow-Credentials",
                         "Access-Control-Expose-Headers", "Vary"):
                if name in upstream:
                    self.send_header(name, upstream[name])
        elif status != 204:
            self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        if status != 204:
            self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if content:
            self.wfile.write(content)

    def authenticated(self):
        header = self.headers.get("Authorization", "").encode()
        expected = f"Bearer {self.server.core.secret}".encode()
        if hmac.compare_digest(header, expected):
            return True
        self.send_json(401, {"error": "invalid Panel credential"})
        return False

    def same_origin(self):
        site = self.headers.get("Sec-Fetch-Site")
        if site in {"cross-site", "same-site"}:
            return False
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        host = self.headers.get("Host", "")
        try:
            source = urlsplit(origin)
            target = urlsplit("//" + host)
            if (source.scheme not in {"http", "https"} or not source.hostname or source.username is not None
                    or source.path or source.query or source.fragment or target.netloc != host):
                return False
            if source.netloc == host:
                return True
            # A reverse proxy may strip the public port. Only a browser's own
            # same-origin metadata can corroborate the original authority.
            return (site == "same-origin" and source.hostname == target.hostname
                    and target.port is None and source.port is not None)
        except ValueError:
            return False

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/healthz":
            self.send_json(200, {"status": "ok"})
            return
        if url.path not in {"/autofallback/core", "/autofallback/state.json",
                            "/autofallback/rules", "/autofallback/subscriptions", "/autofallback/nodes"}:
            self.send_json(404, {"error": "not found"})
            return
        if not self.authenticated():
            return
        if url.path == "/autofallback/core":
            identifier = parse_qs(url.query).get("job", [None])[0]
            try:
                state = self.server.core.snapshot(identifier)
            except KeyError:
                self.send_json(404, {"error": "job not found"})
            else:
                self.send_json(200, state)
        elif url.path == "/autofallback/rules":
            if self.server.core.managed:
                self.send_json(200, self.server.core.managed.listing("rules"))
                return
            try:
                doc = rulesets.editable_document()
            except FileNotFoundError:
                doc = {}
            except (OSError, ValueError):
                self.send_json(500, {"error": "could not read the ruleset"})
                return
            self.send_json(200, {"source": doc.get("source"), "localRules": doc.get("local-rules") or []})
        elif url.path == "/autofallback/subscriptions":
            try:
                status = self.server.core.subscription_status()
            except (OSError, ValueError):
                self.send_json(500, {"error": "could not read subscription pool"})
            else:
                self.send_json(200, status)
        elif url.path == "/autofallback/nodes":
            core = self.server.core
            if core.managed:
                self.send_json(200, core.node_status())
            else:
                self.send_json(404, {"error": "managed node pool is disabled"})
        else:
            try:
                snapshot = (DIAGNOSTICS / "state.json").read_bytes()
            except FileNotFoundError:
                self.send_json(404, {"error": "diagnostics not available yet"})
            else:
                self.send_bytes(200, snapshot)

    def do_POST(self):
        path = urlsplit(self.path).path
        subscription_request = path == "/autofallback/subscriptions"
        preview_request = False
        validation_request = False
        policy_request = path == "/autofallback/policy"
        managed = self.server.core.managed
        actions = {
            "/autofallback/core": (PUBLIC | {"apply", "preview-rules"}) if managed else PUBLIC, "/internal/tasks": TASKS,
            "/autofallback/subscriptions": (managed_store.GROUP_ACTIONS if managed else subscriptions.MUTATIONS) | {"preview"},
            "/autofallback/rules": managed_store.GROUP_ACTIONS | {"local-rules", "validate-local-rule"} if managed else None,
            "/autofallback/nodes": {"select", "mode", "interval", "probe"} if managed else None,
        }.get(path)
        if actions is None and not policy_request:
            self.send_json(404, {"error": "not found"})
            return
        if not self.authenticated():
            return
        if not self.same_origin():
            self.send_json(403, {"error": "request must come from this Panel origin"})
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            limit = {"/autofallback/subscriptions": 16384, "/autofallback/rules": 16384,
                     "/autofallback/core": rulesets.LOCAL_REQUEST_LIMIT + 128}.get(path, 2048)
            if not 1 <= size <= limit or self.headers.get_content_type() != "application/json":
                raise ValueError("expected a small JSON request")
            body = json.loads(self.rfile.read(size))
            if policy_request:
                if not isinstance(body, dict) or type(body.get("autoFallback")) is not bool:
                    raise ValueError("autoFallback must be a boolean")
                self.server.core.set_auto_fallback(body["autoFallback"])
                self.send_json(200, {"autoFallback": body["autoFallback"]})
                return
            if not isinstance(body, dict) or not isinstance(body.get("action"), str) or body["action"] not in actions:
                raise ValueError("unknown Panel action")
            preview_request = subscription_request and body["action"] == "preview"
            validation_request = path == "/autofallback/rules" and body["action"] == "validate-local-rule"
            if preview_request:
                result = self.server.core.preview_subscription(body)
            elif validation_request:
                result = managed.validate_local_rule(body)
            elif managed and path in {"/autofallback/subscriptions", "/autofallback/rules"}:
                self.server.core.edit_managed(path.rsplit("/", 1)[1], body)
                identifier = None
            elif managed and path == "/autofallback/nodes":
                identifier = self.server.core.node_request(body)
            elif subscription_request:
                identifier = self.server.core.update_subscriptions(body)
            else:
                identifier = self.server.core.submit(
                    body["action"], body.get("version", ""), body.get("skipScore") is True,
                    body.get("url", ""), local_rules=body.get("rules"), payload=body,
                )
        except subscription_preview.PreviewError as exc:
            self.send_json(exc.http_status, exc.response)
        except (ValueError, UnicodeError) as exc:
            self.send_json(400, {"error": str(exc) if not isinstance(exc, json.JSONDecodeError) else "invalid JSON"})
        except RuntimeError as exc:
            self.send_json(409, {"error": str(exc)})
        except OSError:
            if policy_request:
                error = "could not update Panel settings"
            elif preview_request:
                failure = subscription_preview.PreviewError("request", "request_failed")
                self.send_json(failure.http_status, failure.response)
                return
            else:
                error = "could not save subscription pool"
            self.send_json(500, {"error": error})
        else:
            if preview_request or validation_request:
                self.send_json(200, result)
            else:
                self.send_json(202 if identifier else 200, {"job": identifier})

    def do_selection(self):
        path = urlsplit(self.path).path
        route = path.rstrip("/")
        if not route.startswith("/proxies/") or "/" in route[len("/proxies/"):]:
            self.send_json(404, {"error": "not found"})
            return
        if not self.authenticated():
            return
        try:
            body = None
            if self.command == "PUT":
                size = int(self.headers.get("Content-Length", 0))
                if not 1 <= size <= 8192:
                    raise ValueError("expected a small selection request")
                body = self.rfile.read(size)
            status, headers, response = self.server.core.manual_selection(
                path, self.command, body, self.headers.get("Origin"),
            )
        except ValueError as exc:
            self.send_json(400, {"error": str(exc)})
        except RuntimeError as exc:
            self.send_json(409, {"error": str(exc)})
        except OSError:
            self.send_json(502, {"error": "could not reach the managed Mihomo controller"})
        else:
            self.send_bytes(status, response, headers)

    do_PUT = do_selection
    do_DELETE = do_selection


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (RUNTIME / ".manager.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manager = CoreManager()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: manager.shutting_down.set())
        with ThreadingHTTPServer(("127.0.0.1", MANAGER_PORT), Handler) as server:
            server.core = manager
            threading.Thread(target=server.serve_forever, daemon=True, kwargs={"poll_interval": 0.2}).start()
            caddy = subprocess.Popen(["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"])
            try:
                while not manager.shutting_down.wait(0.3):
                    if caddy.poll() is not None:
                        raise RuntimeError(f"Caddy stopped with status {caddy.returncode}")
                    manager.tick()
            finally:
                server.shutdown()
                manager.close()
                terminate(caddy, timeout=3)


if __name__ == "__main__":
    main()

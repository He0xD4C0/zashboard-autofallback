"""Candidate identity and health policy for a Panel-managed exit."""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
from urllib.error import HTTPError
from urllib.parse import quote, urlencode

from panel.runtime import controller


HEALTH_URL = "http://www.gstatic.com/generate_204"
HEALTH_EXPECTED_STATUS = 204
HEALTH_TIMEOUT_MS = 3000
HEALTH_INTERVAL_SECONDS = 300
MIN_HEALTH_INTERVAL_SECONDS = 30
MAX_HEALTH_INTERVAL_SECONDS = 3600
FAILURE_THRESHOLD = 3
DEGRADATION_RATIO = 2
DEGRADATION_MARGIN_MS = 300


def validate_interval(seconds):
    if type(seconds) is not int or not MIN_HEALTH_INTERVAL_SECONDS <= seconds <= MAX_HEALTH_INTERVAL_SECONDS:
        raise ValueError(f"Health check interval must be {MIN_HEALTH_INTERVAL_SECONDS}–{MAX_HEALTH_INTERVAL_SECONDS} seconds")
    return seconds


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _revision(proxy):
    return _digest({key: value for key, value in proxy.items() if key != "name"})


@dataclass(frozen=True)
class Node:
    origin: str
    original_name: str
    proxy: dict = field(repr=False)
    discriminator: str = field(default="", repr=False)
    id: str = field(init=False)
    revision: str = field(init=False)

    def __post_init__(self):
        if (not isinstance(self.origin, str) or not self.origin
                or not isinstance(self.original_name, str) or not self.original_name
                or not isinstance(self.discriminator, str)
                or not isinstance(self.proxy, dict) or not isinstance(self.proxy.get("name"), str)
                or not self.proxy["name"]):
            raise ValueError("invalid managed node")
        object.__setattr__(self, "proxy", deepcopy(self.proxy))
        object.__setattr__(self, "id", _digest([self.origin, self.original_name, self.discriminator]))
        object.__setattr__(self, "revision", _revision(self.proxy))

    @property
    def name(self):
        return self.proxy["name"]

    def to_dict(self):
        """Return private pool data with credentials. Do not expose it to clients."""
        return {"origin": self.origin, "originalName": self.original_name,
                "discriminator": self.discriminator, "proxy": deepcopy(self.proxy)}

    @classmethod
    def from_dict(cls, saved):
        return cls(saved["origin"], saved["originalName"], saved["proxy"], saved.get("discriminator", ""))


def build_pool(sources):
    """Build an ordered pool from eligible (stable origin, proxy list) pairs."""
    entries = [(origin, proxy) for origin, proxies in sources for proxy in proxies]
    names_per_origin = Counter((origin, proxy["name"]) for origin, proxy in entries)
    repeats = Counter()
    display_names = set()
    nodes = []
    for origin, proxy in entries:
        original = display = proxy["name"]
        if display in display_names:
            label = f"[{origin}] {original}"
            display = label
            suffix = 2
            while display in display_names:
                display = f"{label} #{suffix}"
                suffix += 1
        display_names.add(display)
        discriminator = ""
        if names_per_origin[origin, original] > 1:
            # Distinct nodes with one name in one source must not exchange
            # their identities when the subscription reorders them.
            revision = _revision(proxy)
            key = origin, original, revision
            repeats[key] += 1
            discriminator = f"{revision}:{repeats[key]}"
        nodes.append(Node(origin, original, {**proxy, "name": display}, discriminator))
    return tuple(nodes)


def find_node(pool, node_id=None, *, legacy_name=None):
    """Resolve a stored ID, or migrate a unique legacy display name once."""
    if node_id is not None:
        return next((node for node in pool if node.id == node_id), None)
    matches = [node for node in pool if node.name == legacy_name]
    return matches[0] if len(matches) == 1 else None


def _finite(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _valid_delay(value):
    return _finite(value) and 0 < value <= HEALTH_TIMEOUT_MS


class ProbeUnavailable(RuntimeError):
    """The probe did not observe a result that can be attributed to this node."""


def probe_node(name, api, *, secret=None):
    """Return milliseconds for an HTTP 204, or None for a confirmed node failure."""
    path = "/proxies/" + quote(name, safe="")
    query = urlencode({"url": HEALTH_URL, "expected": HEALTH_EXPECTED_STATUS, "timeout": HEALTH_TIMEOUT_MS})
    try:
        result = controller(f"{path}/delay?{query}", api, HEALTH_TIMEOUT_MS / 1000 + 2, secret=secret)
    except HTTPError as exc:
        if exc.code in (503, 504):
            exc.close()
            return None
        exc.close()
        raise ProbeUnavailable("probe controller rejected the request") from exc
    except (OSError, ValueError) as exc:
        raise ProbeUnavailable("probe controller did not return a result") from exc
    try:
        # Mihomo can return a positive delay for a response bearing the wrong
        # status code. The per-URL health result explicitly checks expected=204.
        state = controller(path, api, 2, secret=secret)["extra"][HEALTH_URL]["alive"]
        if state is False:
            return None
        delay = result["delay"]
        if state is True and _valid_delay(delay):
            return delay
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ProbeUnavailable("probe controller did not confirm HTTP 204") from exc
    raise ProbeUnavailable("probe controller returned an invalid health result")


@dataclass(frozen=True)
class Observation:
    at: float
    delay_ms: float | None
    probe_available: bool = True

    def __post_init__(self):
        if (not _finite(self.at) or self.at < 0 or type(self.probe_available) is not bool
                or self.delay_ms is not None and (not self.probe_available or not _valid_delay(self.delay_ms))):
            raise ValueError("invalid node health observation")


@dataclass(frozen=True)
class Decision:
    node: Node
    reason: str


class NodeHealth:
    """Keep only the latest rounds for each current node revision."""

    def __init__(self, interval_seconds=HEALTH_INTERVAL_SECONDS):
        self.interval_seconds = interval_seconds
        self._history = {}

    @property
    def freshness_seconds(self):
        return self.interval_seconds * 1.5

    def observe(self, node, delay_ms, *, now=None, probe_available=True):
        """Use the same wall-clock timestamp for all results in a probe round."""
        sample = Observation(time.time() if now is None else now, delay_ms, probe_available)
        recent = self._samples(node)
        if recent and abs(sample.at - recent[-1].at) > self.freshness_seconds:
            recent = ()
        if recent and sample.at <= recent[-1].at:
            return
        samples = (*recent, sample)[-FAILURE_THRESHOLD:]
        self._history[node.id] = (node.revision, samples)

    def _samples(self, node):
        revision, recent = self._history.get(node.id, (None, ()))
        if revision != node.revision:
            return ()
        for index in range(len(recent) - 1, 0, -1):
            if recent[index].at - recent[index - 1].at > self.freshness_seconds:
                return recent[index:]
        return recent

    def latest(self, node, *, now=None):
        """Return the latest observation only if it is fresh for this revision."""
        now = time.time() if now is None else now
        recent = self._samples(node)
        return recent[-1] if recent and 0 <= now - recent[-1].at <= self.freshness_seconds else None

    def failure_since(self, node):
        start = None
        for sample in reversed(self._samples(node)):
            if not sample.probe_available or sample.delay_ms is not None:
                break
            start = sample.at
        return start

    def to_dict(self, pool=None):
        """Serialize measurements without credentials. Supplying a pool prunes old revisions."""
        matching = None if pool is None else {node.id: node.revision for node in pool}
        return {
            key: {"revision": revision, "samples": [
                {"at": sample.at, "delayMs": sample.delay_ms, "probeAvailable": sample.probe_available}
                for sample in samples
            ]}
            for key, (revision, samples) in self._history.items()
            if matching is None or matching.get(key) == revision
        }

    @classmethod
    def from_dict(cls, saved, interval_seconds=HEALTH_INTERVAL_SECONDS):
        health = cls(interval_seconds)
        if not isinstance(saved, dict):
            return health
        for key, entry in saved.items():
            try:
                revision = entry["revision"]
                records = entry["samples"]
                if (not isinstance(key, str) or not isinstance(revision, str)
                        or not isinstance(records, list) or not 1 <= len(records) <= FAILURE_THRESHOLD):
                    continue
                samples = tuple(Observation(sample["at"], sample["delayMs"], sample["probeAvailable"])
                                for sample in records)
                if any(b.at <= a.at for a, b in zip(samples, samples[1:])):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            health._history[key] = (revision, samples)
        return health

    def choose(self, pool, active_id, auto_fallback, *, scores=None, now=None):
        """Choose a measured alternative. Manual preference permits hard failover only."""
        now = time.time() if now is None else now
        scores = scores or {}
        pool = tuple(pool)
        active = find_node(pool, active_id)
        if active_id is not None and active is None:
            # A disappearing entry does not prove a still-running exit failed.
            return None
        observed = self.latest(active, now=now) if active is not None else None
        if active is not None and observed is None:
            return None
        alternatives = [node for node in pool if node.id != active_id
                        and (sample := self.latest(node, now=now)) is not None
                        and sample.delay_ms is not None
                        and (observed is None or sample.at >= observed.at)]

        def rank(node):
            score = scores.get(node.id)
            return (0, -score) if _finite(score) else (1, 0)

        if not alternatives:
            return None
        if active is None:
            return Decision(min(alternatives, key=rank), "no-active-node")
        recent = self._samples(active)
        if len(recent) < FAILURE_THRESHOLD:
            return None
        if all(sample.probe_available and sample.delay_ms is None for sample in recent):
            return Decision(min(alternatives, key=rank), "hard-failure")
        if auto_fallback and all(sample.delay_ms is not None for sample in recent):
            faster = [node for node in alternatives if self._sustained_improvement(recent, node)]
            if faster:
                return Decision(min(faster, key=rank), "sustained-degradation")
        return None

    def _sustained_improvement(self, active_samples, alternative):
        comparison = {sample.at: sample.delay_ms for sample in self._samples(alternative)}
        for sample in active_samples:
            delay = comparison.get(sample.at)
            if (delay is None or sample.delay_ms <= DEGRADATION_RATIO * delay
                    or sample.delay_ms - delay < DEGRADATION_MARGIN_MS):
                return False
        return True

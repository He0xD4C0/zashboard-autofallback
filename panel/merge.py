#!/usr/bin/env python3
"""Render a managed Mihomo config from its startup policy and subscriptions.

The startup policy comes from the data volume's panel/mihomo-base.yaml. Each enabled subscription
contributes nodes in volume order. Only the first enabled subscription supplies
optional subscription rules. Colliding node names are prefixed with their
subscription name so existing selections survive adding another subscription.

  * transparent proxy pinned on TPROXY_PORT (consumed by the egress container in a
    separate stack,
    which lives in the kernel and is therefore untouched by GUI edits)
  * IPv4 DNS with Ali DoH for primary and direct lookups, and Cloudflare
    and Google DoH as fallbacks for non-CN results and known non-CN domains.
    GeoIP and GeoSite updates go through the exit group.
  * sniff intercepted flows for domain rules while retaining the destination
    IPv4 supplied by the managed DNS service
  * `出口` is the single fallback group for proxied traffic. AI and optional
    site health are still measured when ranking nodes by their overall score.
  * Baidu / Bilibili domain families are pinned DIRECT ahead of the
    subscription's rules, so a sniffed flow that no rule covers cannot fall
    through to MATCH and come back from abroad
  * Steam is split by endpoint instead of proxied wholesale (see STEAM_RULES):
    depot CDN, CM, client-update and static hosts leave directly, the blocked
    handful (api/store/community) via `出口`. Proxying all of it made Steam
    report `"countrycode":"US"` and hand the client overseas download edges
  * banned regions (`BAN_NODE`) and pseudo-nodes (`INFO_NODE`) are deleted from
    the node table and from every group, so no rule, fallback or GUI pick can
    reach them
  * `local-nodes.yaml` holds nodes no subscription publishes (hand-converted
    share URIs); they are merged ahead of the subscription nodes and into
    `出口`, because a refresh rebuilds both from scratch
  * everything above is re-asserted on the finished config (`_assert_policy`),
    so a subscription refresh can never install a file that quietly lost the
    AI routing, address preservation or the final MATCH rule
"""

import copy
import ipaddress
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath

import yaml

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.rules import RULE_SET_REFERENCE, required_rules

PLACEHOLDER_MARKERS = ("未授权", "已过期", "需要续费", "请先关闭代理")

# 部署入站和 API 密钥由运行环境提供。
API_SECRET = os.environ.get("MIHOMO_SECRET", "")
API_LISTEN = os.environ.get("MIHOMO_API_LISTEN", "127.0.0.1:9090")
MIXED_PORT = int(os.environ.get("MIHOMO_MIXED_PORT", "7897"))
# 透明代理端口由出口容器消费；开发栈没有出口容器时留空即可不生成该键。
TPROXY_PORT = os.environ.get("MIHOMO_TPROXY_PORT", "7898")

# Nodes that no subscription publishes (hand-converted share URIs). Read on
# every merge so a subscription refresh cannot drop them.
LOCAL_NODES = os.environ.get(
    "MIHOMO_LOCAL_NODES",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "local-nodes.yaml"),
)

DEFAULT_STARTUP_TEMPLATE = Path(__file__).with_name("mihomo-base.yaml")
EXIT_GROUP = "出口"
INFO_NODE = re.compile(r"剩余流量|距离下次重置|套餐到期|官网：")
# Nodes whose name matches this are removed from the node table and every group,
# so neither rules, the fallback group nor the GUI can ever select them.
BAN_NODE = re.compile(r"香港|🇭🇰")


def _blocked(name: str) -> bool:
    """Pseudo-nodes (流量/到期提示) and banned regions are never selectable."""
    return bool(INFO_NODE.search(name) or BAN_NODE.search(name))


def _local_nodes() -> list:
    """Host-only nodes, in file order (they are tried first, see `main`)."""
    if not os.path.exists(LOCAL_NODES):
        return []
    with open(LOCAL_NODES, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or []
    entries = doc.get("proxies") if isinstance(doc, dict) else doc
    if not isinstance(entries, list):
        raise SystemExit(f"rejected: {LOCAL_NODES} is not a proxy list")
    return [p for p in entries if isinstance(p, dict) and p.get("name")]


def _load_source(path: str, tag: str) -> dict:
    """Read one pool entry and reject the shapes a refresh can produce.

    A dead subscription still answers 200 with a single "expired" pseudo-node
    (or with no node at all), so both cases fail here instead of installing a
    pool entry that silently contributes nothing.
    """
    with open(path, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh)
    if not isinstance(doc, dict):
        raise SystemExit(f"rejected: {tag} subscription is not a YAML mapping")
    entries = [p for p in (doc.get("proxies") or []) if isinstance(p, dict) and p.get("name")]
    if not entries:
        raise SystemExit(f"rejected: {tag} subscription published no proxies")
    bad = [str(p["name"]) for p in entries if any(m in str(p["name"]) for m in PLACEHOLDER_MARKERS)]
    if bad:
        raise SystemExit(f"rejected: {tag} subscription has a placeholder node: {bad[0]}")
    return doc


def _unique(base: str, seen: set) -> str:
    candidate, index = base, 2
    while candidate in seen:
        candidate = f"{base} #{index}"
        index += 1
    return candidate


def _merge(tagged: list) -> list:
    """Flatten the pool in declaration order.

    Order is the preference order of `出口`, so the first pool that
    has a healthy node serves the traffic. Only colliding names are rewritten:
    renaming every node would drop the GUI's stored selections on the day a
    second subscription is added.
    """
    seen = set()
    merged = []
    for tag, entries in tagged:
        for proxy in entries:
            name = str(proxy["name"])
            if name in seen:
                name = _unique(f"[{tag}] {name}", seen)
            seen.add(name)
            merged.append({**proxy, "name": name})
    return merged


HEALTH_URL = "http://www.gstatic.com/generate_204"
HEALTH_INTERVAL = 300

AI_DOMAINS = (
    "chatgpt.com",
    "chat.com",
    "openai.com",
    "oaistatic.com",
    "oaiusercontent.com",
    "sora.com",
)
AI_RULES = [f"DOMAIN-SUFFIX,{d},{EXIT_GROUP}" for d in AI_DOMAINS]

# Optional site rules pin the domains to the shared exit. The configured
# health URL still contributes to the node score.
def _site_config():
    """(enabled, health_url, rules) - 域名与探针必须成对出现。"""
    domains = tuple(
        d.strip().lower()
        for d in os.environ.get("MIHOMO_SITE_DOMAINS", "").split(",")
        if d.strip()
    )
    url = os.environ.get("MIHOMO_SITE_HEALTH_URL", "").strip()
    if domains and not url:
        raise SystemExit(
            "rejected: MIHOMO_SITE_DOMAINS is set but MIHOMO_SITE_HEALTH_URL is empty - "
            "site scoring requires a health URL"
        )
    return bool(domains), url, [f"DOMAIN-SUFFIX,{d},{EXIT_GROUP}" for d in domains]


SITE_ENABLED, SITE_HEALTH_URL, SITE_RULES = _site_config()

# 规则层：上游仓库的精简快照（只含 rule-providers 与 rules）。规则里的目标组名保持
# 上游原样，由 TARGET_MAP 落到本项目的组；缺文件时跳过（测试与最小部署也能跑）。
_HERE = os.path.dirname(os.path.abspath(__file__))
RULESET = os.environ.get(
    "MIHOMO_RULESET", os.path.join(_HERE, os.pardir, "rules", "metacubex-mainland.yaml")
)
# 是否保留订阅自带的规则。默认丢弃：订阅规则与 curated 规则集常打架，且会引用
# 订阅自己的组（U3 之后那些组会被隐藏）。
SUB_RULES = os.environ.get("MIHOMO_SUB_RULES", "0") not in ("", "0", "false", "no")
# 规则集下载走哪条路：默认 DIRECT。内核默认按规则路由，而规则里 github 往往指向
# "国外流量"——出口组还没选好节点时会把规则集拉空（实测 EOF / connection refused）。
# 本机直连 raw.githubusercontent 可用，所以默认 DIRECT；直连不通的环境改这里。
RULESET_PROXY = os.environ.get("MIHOMO_RULESET_PROXY", "DIRECT")

# 上游目标组 -> 本项目落点。默认一律 `出口`；表里只列需要区别对待的。
TARGET_MAP = {
    "直接连接": "DIRECT",
    "国内流量": "DIRECT",
    "抖快书定位": "DIRECT",  # 抖音/快手地区服务，直连保持国内口径
    "DIRECT": "DIRECT",
    "REJECT": "REJECT",
    "REJECT-DROP": "REJECT-DROP",
    "PASS": "PASS",
}
TARGET_DEFAULT = EXIT_GROUP

# score.py measures every node per platform (and adds a small bonus for the
# preferred region). A fallback group serves its first healthy member, so
# ordering by that score instead of subscription order is what makes selection
# quality-driven. A stale file is ignored rather than trusted.
# 评分快照：默认落在数据根的 artifacts/ 下（脚本目录永远不会有运行期数据）
SCORES = os.environ.get(
    "MIHOMO_SCORES",
    os.path.join(os.environ.get("DATA_DIR", "/data"), "artifacts", "scores.json"),
)
# 数据契约：阈值 = 2 × 刷新周期（docs/DATA.md）。默认刷新 6h -> 12h。
SCORES_MAX_AGE = int(os.environ.get("MIHOMO_SCORES_MAX_AGE", str(12 * 3600)))

# Domains that must always leave from this node's own network. GEOIP,CN cannot
# cover them on its own: a sniffed flow has no destination IP, so a domain that
# the subscription has no rule for falls through to MATCH and gets proxied
# (observed on i1/i3.hdslb.com). bilibili.tv is deliberately absent - that one
# is the overseas site and belongs on the exit group.
CN_DIRECT_DOMAINS = (
    "baidu.com",
    "bdurl.net",
    "bdurl.cn",
    "bdstatic.com",
    "bdimg.com",
    "bilibili.com",
    "bilivideo.com",
    "hdslb.com",
    "hdslb.org",
    "biliapi.net",
    "biliimg.com",
    "biligame.com",
    "bili2233.cn",
    "b23.tv",
)
CN_DIRECT_RULES = [f"DOMAIN-SUFFIX,{d},DIRECT" for d in CN_DIRECT_DOMAINS]

# --- Steam ---------------------------------------------------------------
# Measured from this node: only a few Steam endpoints are blocked
# (api.steampowered.com 0/8 attempts, steamcommunity.com connect timeout,
# store.steampowered.com 1/3), while depot CDN, client-update, CM
# (steamserver.net) and the static hosts answer directly. Proxying the whole
# client - which is what MATCH does - also made Steam answer with
# `"countrycode":"US"` and hand out overseas edges (Fastly Tokyo, Alibaba HK),
# so every game download crossed the exit node. Split it by endpoint instead.
#
# CM servers are also dialled by cached IP without a DNS lookup, so Valve's own
# prefixes stay pinned DIRECT too; a CM reached abroad is what moves the login
# cell - and with it the download region - out of CN.
STEAM_DIRECT_DOMAINS = (
    "steamcontent.com",      # steampipe depot CDN: all game downloads
    "steamserver.net",       # CM / cell servers
    "steamstatic.com",       # client-update, store and community statics
    "steamusercontent.com",  # screenshots, workshop images
    "steamgames.com",        # partner assets the store pulls
)
STEAM_DIRECT_HOSTS = (
    "steamcdn-a.akamaihd.net",
    "media.steampowered.com",
    "login.steampowered.com",  # answers 302 directly
)
STEAM_PROXY_DOMAINS = (
    "steamcommunity.com",  # connect timeout direct
    "steampowered.com",    # api / store / checkout / help time out or flap
    "steam-chat.com",      # friend chat + voice
)
# AS32590 (Valve), IPv4 only, live BGP data collapsed to containing prefixes.
STEAM_DIRECT_CIDRS = (
    "45.121.184.0/24",
    "103.10.124.0/23",
    "103.28.54.0/24",
    "146.66.152.0/24",
    "146.66.155.0/24",
    "155.133.224.0/21",
    "155.133.236.0/22",
    "155.133.240.0/23",
    "155.133.244.0/24",
    "155.133.246.0/24",
    "155.133.248.0/22",
    "155.133.252.0/24",
    "155.133.254.0/23",
    "162.254.192.0/21",
    "185.25.180.0/24",
    "185.25.182.0/23",
    "192.69.96.0/22",
    "205.196.6.0/24",
    "208.64.200.0/22",
    "208.78.164.0/22",
)
# Domain rules before the CIDR block: the proxy entries must be able to win
# over a broad Valve prefix, and both must precede the subscription's
# DOMAIN-KEYWORD rules (google2.cdn.steampipe... matched `google` before).
STEAM_RULES = (
    [f"DOMAIN,{h},DIRECT" for h in STEAM_DIRECT_HOSTS]
    + [f"DOMAIN-SUFFIX,{d},DIRECT" for d in STEAM_DIRECT_DOMAINS]
    + [f"DOMAIN-SUFFIX,{d},{EXIT_GROUP}" for d in STEAM_PROXY_DOMAINS]
    + [f"IP-CIDR,{c},DIRECT,no-resolve" for c in STEAM_DIRECT_CIDRS]
)
GEO_UPDATE_HOST = "raw.githubusercontent.com"
PINNED_RULES = [f"DOMAIN,{GEO_UPDATE_HOST},{EXIT_GROUP}"] + SITE_RULES + AI_RULES + CN_DIRECT_RULES + STEAM_RULES


def _assert_policy(cfg: dict, template: dict, fixed_rules: list[str]) -> None:
    """Refuse to write a config that lost a pinned policy.

    A subscription refresh rebuilds this file from scratch, so a regression in
    the code above would silently hand peers a working-looking config without
    the AI routing or destination address preservation. Fail before install
    instead, leaving the previous config.yaml in place.
    """
    groups = {
        g.get("name"): g for g in cfg.get("proxy-groups") or [] if isinstance(g, dict)
    }
    rules = [r for r in cfg.get("rules") or [] if isinstance(r, str)]
    lost = []
    if (groups.get(EXIT_GROUP) or {}).get("url") != HEALTH_URL:
        lost.append(f"{EXIT_GROUP} health check")
    if set(groups) != {EXIT_GROUP} or groups[EXIT_GROUP].get("type") != "fallback":
        lost.append("one fallback exit")
    changed_settings = [key for key, value in template.items() if cfg.get(key) != value]
    if changed_settings:
        lost.append("startup settings: " + ", ".join(changed_settings))
    if rules[:len(fixed_rules)] != fixed_rules:
        lost.append("AI / CN-direct / Steam rules not first")
    if not rules or rules[-1] != f"MATCH,{EXIT_GROUP}":
        lost.append("final MATCH rule")
    if lost:
        raise SystemExit("rejected: generated config lost pinned policy: " + ", ".join(lost))


def _load_ruleset(path=None):
    """Return providers, ordered rules and the requested project rule prefix."""
    path = RULESET if path is None else path
    if not path or not os.path.exists(path):
        if path and os.environ.get("MIHOMO_RULESET"):
            raise SystemExit(f"rejected: configured ruleset is missing: {path}")
        print(f"note: no ruleset at {path} - subscription rules stay in use", file=sys.stderr)
        return {}, [], PINNED_RULES
    with open(path, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    providers = doc.get("rule-providers") or {}
    rules = doc.get("rules") or []
    if not isinstance(providers, dict) or not isinstance(rules, list) or not rules:
        raise SystemExit(f"rejected: ruleset {path} needs rule-providers and rules")
    pinned = doc.get("pinned-providers") or {}
    fixed = [] if doc.get("prepend-project-rules") is False else PINNED_RULES
    local = [rule for rule in (doc.get("local-rules") or []) if rule not in fixed]
    return {name: pinned.get(name, spec) for name, spec in providers.items()}, [*local, *map(str, rules)], fixed


def _map_rule(rule: str) -> str:
    """上游规则的目标组换成本项目的组；MATCH 由调用方统一追加。"""
    parts = [p.strip() for p in rule.split(",")]
    keyword = parts[0].upper()
    if keyword in ("MATCH", "FINAL") and len(parts) >= 2:
        parts[1] = TARGET_MAP.get(parts[1], TARGET_DEFAULT)
        return ",".join(parts)
    if keyword == "SUB-RULE":
        return ",".join(parts)
    if keyword in {"AND", "OR", "NOT"}:
        # AND,((DST-PORT,443),(NETWORK,UDP)),REJECT -> 目标在最后一段
        target = -2 if parts[-1] == "no-resolve" else -1
        parts[target] = TARGET_MAP.get(parts[target], TARGET_DEFAULT)
        return ",".join(parts)
    if len(parts) >= 3:
        parts[2] = TARGET_MAP.get(parts[2], TARGET_DEFAULT)
    return ",".join(parts)


def _map_rules(rules) -> list:
    return [
        _map_rule(rule)
        for rule in rules
        if rule.split(",", 1)[0].strip().upper() not in ("MATCH", "FINAL")
    ]


def merge_subscription_providers(config, providers, subscription_rules):
    sub_rules = {name: [_map_rule(rule) for rule in entries]
                 for name, entries in (config.get("sub-rules") or {}).items()}
    definitions = config.get("rule-providers") or {}
    required = required_rules({"rules": subscription_rules, "sub-rules": sub_rules})
    names = required & definitions.keys()
    reserved = providers.keys() | names
    renamed = {}
    for name in sorted(names):
        spec = definitions[name]
        if not re.fullmatch(r"[\w.-]+", name) or name in {".", ".."} or not isinstance(spec, dict):
            raise ValueError("invalid subscription rule provider")
        target = name
        if name in providers:
            base = f"subscription-{name}"
            target, index = base, 2
            while target in reserved:
                target = f"{base}-{index}"
                index += 1
            reserved.add(target)
            renamed[name] = target

        spec = dict(spec)
        if spec.get("type") == "http":
            spec["path"] = f"./rule-providers/subscription/{target}.mrs"
            spec["proxy"] = RULESET_PROXY
        elif spec.get("type") == "file":
            parts = PurePosixPath(spec.get("path") or "").parts
            if len(parts) < 2 or parts[0] != "rule-providers" or ".." in parts:
                raise ValueError(f"subscription rule provider {name} must use a file in rule-providers/")
        elif spec.get("type") != "inline":
            raise ValueError(f"unsupported subscription rule provider: {name}")
        providers[target] = spec

    def rewrite(rule):
        return RULE_SET_REFERENCE.sub(
            lambda match: match[1] + renamed.get(match[2].strip(), match[2]), rule,
        )

    if sub_rules:
        config["sub-rules"] = {
            name: [rewrite(rule) for rule in entries] for name, entries in sub_rules.items()
        }
    return [rewrite(rule) for rule in subscription_rules] if renamed else subscription_rules


def apply_rules(config, subscription_rules, path=None):
    providers, selected, fixed = _load_ruleset(path)
    rules = _map_rules(selected)
    for name, spec in providers.items():
        if isinstance(spec, dict) and spec.get("type") == "http":
            spec.setdefault("path", f"./rule-providers/{name}.mrs")
            spec.setdefault("proxy", RULESET_PROXY)
    if (SUB_RULES and fixed) or not rules:
        rules.extend(merge_subscription_providers(config, providers, subscription_rules))
    else:
        config.pop("sub-rules", None)
        if subscription_rules:
            print(f"note: dropping {len(subscription_rules)} subscription rule(s)", file=sys.stderr)
    config["rules"] = [*fixed, *rules, f"MATCH,{EXIT_GROUP}"]
    if providers:
        config["rule-providers"] = providers
    else:
        config.pop("rule-providers", None)
    return fixed


def installed_subscription_rules(config, active):
    _, selected, fixed = _load_ruleset(active)
    curated = _map_rules(selected)
    rules = config["rules"]
    if rules and rules[-1] == f"MATCH,{EXIT_GROUP}":
        # Startup restore removes repeated copies of the project's fixed rules.
        for entries in (curated, [rule for rule in curated if rule not in fixed]):
            prefix = [*fixed, *entries]
            if rules[:len(prefix)] == prefix:
                return rules[len(prefix):-1]
    raise ValueError("installed rules differ from the active ruleset; refresh configuration first")


def _score_table() -> dict:
    """name -> (final, {platform: score + region bonus}); {} when missing/stale."""
    try:
        if time.time() - os.path.getmtime(SCORES) > SCORES_MAX_AGE:
            return {}
        with open(SCORES, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return {}
    table = {}
    for name, info in (doc.get("nodes") or {}).items():
        try:
            bonus = float(info.get("bonus") or 0.0)
            platforms = {
                key: float(cell.get("score") or 0.0) + bonus
                for key, cell in (info.get("platforms") or {}).items()
            }
            final = float(info.get("final") or 0.0)
        except (AttributeError, TypeError, ValueError):
            # 快照被外部改坏时只丢这一条，不让整轮刷新失败
            print(f"note: ignoring malformed score entry {name!r}", file=sys.stderr)
            continue
        table[str(name)] = (final, platforms)
    return table


def _rank(nodes: list, scores: dict) -> list:
    """Best score first; ties and unscored nodes keep the subscription order."""
    if not scores:
        return list(nodes)

    def key(name: str):
        entry = scores.get(name)
        if entry is None:
            return (1, 0.0)
        final, _ = entry
        return (0, -final)

    return sorted(nodes, key=key)


def seed_startup_template(data_dir: Path) -> Path:
    path = data_dir / "panel" / DEFAULT_STARTUP_TEMPLATE.name
    if not path.exists():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix=".mihomo-base.", dir=path.parent) as seed:
            seed.write(DEFAULT_STARTUP_TEMPLATE.read_bytes())
            seed.flush()
            os.fsync(seed.fileno())
            try:
                os.link(seed.name, path)
            except FileExistsError:
                pass
    return path


def read_startup_template() -> dict:
    data_dir = os.environ.get("DATA_DIR")
    path = seed_startup_template(Path(data_dir)) if data_dir else DEFAULT_STARTUP_TEMPLATE
    try:
        template = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        raise ValueError(f"invalid YAML in startup template: {path}") from None
    if not isinstance(template, dict) or not template or not all(isinstance(key, str) for key in template):
        raise ValueError(f"startup template must be a nonempty mapping: {path}")
    managed = {
        "proxies", "proxy-providers", "proxy-groups", "rules", "rule-providers", "sub-rules",
        "mixed-port", "lan-allowed-ips", "external-controller", "tproxy-port", "secret", "authentication",
    }
    if reserved := managed & template.keys():
        raise ValueError(f"startup template contains managed settings: {', '.join(sorted(reserved))}")
    return template


def startup_config(template: dict):
    cfg = copy.deepcopy(template)
    cfg["mixed-port"] = MIXED_PORT
    cidrs = os.environ.get("MIHOMO_LAN_ALLOWED_IPS", "127.0.0.0/8,10.0.0.0/8")
    cfg["lan-allowed-ips"] = [str(ipaddress.ip_network(cidr.strip())) for cidr in cidrs.split(",")]
    cfg["external-controller"] = API_LISTEN
    if not API_SECRET:
        raise SystemExit("rejected: MIHOMO_SECRET is empty - the API would be unauthenticated")
    cfg["secret"] = API_SECRET
    if TPROXY_PORT:
        cfg["tproxy-port"] = int(TPROXY_PORT)
    return cfg


def exit_group(members):
    return {
        "name": EXIT_GROUP,
        "type": "fallback",
        "proxies": members,
        "url": HEALTH_URL,
        "interval": HEALTH_INTERVAL,
        "timeout": 3000,
        "max-failed-times": 3,
        "expected-status": 204,
        "lazy": False,
    }


def restore(path, ruleset_path=None):
    with open(path, encoding="utf-8") as fh:
        previous = yaml.safe_load(fh)
    if not isinstance(previous, dict):
        raise SystemExit("installed configuration has no nodes")
    groups = [group for group in previous.get("proxy-groups", []) if group.get("name") == EXIT_GROUP]
    if len(groups) != 1 or not groups[0].get("proxies"):
        raise SystemExit("installed configuration has no usable exit group")
    members = groups[0]["proxies"]
    proxies = previous.get("proxies")
    if not proxies and not (proxies == [] and members == ["REJECT"]):
        raise SystemExit("installed configuration has no nodes")

    template = read_startup_template()
    cfg = startup_config(template)
    cfg["proxies"] = proxies
    cfg["proxy-groups"] = [exit_group(members)]
    fixed = _load_ruleset(ruleset_path)[2] if ruleset_path is not None else PINNED_RULES
    if fixed:
        for key in ("rule-providers", "sub-rules"):
            if key in previous:
                cfg[key] = previous[key]
        remaining = [rule for rule in _map_rules(previous.get("rules", [])) if rule not in fixed]
        cfg["rules"] = [*fixed, *remaining, f"MATCH,{EXIT_GROUP}"]
    else:
        apply_rules(cfg, [], ruleset_path)
    _assert_policy(cfg, template, fixed)
    with open(path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(cfg, fh, allow_unicode=True, sort_keys=False)


def main(dst: str, srcs: list) -> None:
    docs = []
    for path in srcs:
        tag = os.path.splitext(os.path.basename(path))[0]
        docs.append((tag, _load_source(path, tag)))

    first = docs[0][1] if docs else {}
    template = read_startup_template()
    cfg = startup_config(template)
    for key in ("rule-providers", "sub-rules"):
        if key in first:
            cfg[key] = first[key]
    proxies = _merge([(tag, doc.get("proxies") or []) for tag, doc in docs])
    names = [str(p["name"]) for p in proxies]

    # --- exit group: first healthy node in subscription order -------------
    # Host-only nodes lead the list: a fallback group serves traffic from its
    # first healthy member, so file order is the actual preference order.
    local = [p for p in _local_nodes() if not _blocked(str(p["name"]))]
    local_names = [str(p["name"]) for p in local]
    nodes = local_names + [
        n for n in names if n and not _blocked(n) and n not in local_names
    ]
    if not nodes and docs:
        raise SystemExit("rejected: no usable nodes for exit group")

    scores = _score_table()
    if not scores:
        print(
            f"note: {os.path.basename(SCORES)} missing or older than "
            f"{SCORES_MAX_AGE // 3600}h - keeping subscription order",
            file=sys.stderr,
        )
    elif not any(n in scores for n in nodes):
        print(
            "note: no node in the pool has a score (names changed?) - "
            "keeping subscription order",
            file=sys.stderr,
        )

    cfg["proxy-groups"] = [exit_group(_rank(nodes, scores) or ["REJECT"])]

    subscription_rules = _map_rules(rule for rule in first.get("rules", []) if isinstance(rule, str))
    fixed = apply_rules(cfg, [rule for rule in subscription_rules if rule not in PINNED_RULES])

    # banned regions and pseudo-nodes never reach the node table at all
    cfg["proxies"] = local + [
        p
        for p in proxies
        if not _blocked(str(p.get("name", ""))) and str(p.get("name", "")) not in local_names
    ]

    _assert_policy(cfg, template, fixed)

    tmp = dst + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        yaml.safe_dump(cfg, fh, allow_unicode=True, sort_keys=False)
    os.replace(tmp, dst)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--restore":
        restore(sys.argv[2])
        sys.exit(0)
    if len(sys.argv) < 3:
        raise SystemExit(
            f"usage: {sys.argv[0]} <output.yaml> <subscription.yaml> [more.yaml ...]"
        )
    main(sys.argv[1], sys.argv[2:])

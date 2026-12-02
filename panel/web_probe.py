"""Measure completed HTTPS downloads through a node-specific HTTP proxy."""

import os
import subprocess
import time
from html.parser import HTMLParser
from urllib.parse import urlsplit

WEB_URLS = {
    "github": "https://github.com/",
    "gemini": "https://gemini.google.com/app",
    "wikipedia": "https://www.wikipedia.org/",
}
GEMINI_SCRIPT = "https://gemini.gstatic.com/_/mss/boq-gemini-web-uiserver/_/js/"
MAX_BODY_BYTES = 2 * 1024 * 1024
HTML_TYPE = "text/html"
JS_TYPES = {"text/javascript", "application/javascript"}
DESKTOP_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
WIKIPEDIA_USER_AGENT = (
    "Zashboard-Autofallback-Bot/1.0 (+https://github.com/He0xD4C0/zashboard-autofallback)"
)


class GeminiBundle(HTMLParser):
    url = None

    def handle_starttag(self, tag, attrs):
        if self.url is not None or tag not in {"script", "link"}:
            return
        url = dict(attrs).get("src" if tag == "script" else "href") or ""
        if url.startswith("//"):
            url = "https:" + url
        if url.startswith(GEMINI_SCRIPT):
            self.url = url


def download(url, proxy_url, deadline, *, keep_body=False, user_agent=DESKTOP_USER_AGENT):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    try:
        result = subprocess.run(
            [
                "curl", "--disable", "--silent", "--globoff", "--compressed",
                "--proxy", proxy_url, "--noproxy", "", "--proto", "=https",
                "--proto-redir", "=https", "--location", "--max-redirs", "6",
                "--user-agent", user_agent, "--header", "Accept-Language: en-US,en;q=0.9",
                "--cookie", "", "--max-time", f"{remaining:.3f}",
                "--max-filesize", str(MAX_BODY_BYTES),
                "--output", "-" if keep_body else os.devnull,
                "--write-out", "%{stderr}%{http_code}\t%{time_total}\t%{size_download}"
                               "\t%{content_type}\t%{url_effective}", "--url", url,
            ],
            capture_output=True,
            timeout=remaining,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    if result.returncode:
        return None
    try:
        status, elapsed, size, content_type, final_url = result.stderr.decode().split("\t")
        elapsed_ms = float(elapsed) * 1000
        size_bytes = int(size)
    except ValueError:
        return None
    if status != "200" or not 1024 <= size_bytes <= MAX_BODY_BYTES:
        return None
    media_type = content_type.split(";", 1)[0].strip().lower()
    return elapsed_ms, final_url, media_type, result.stdout


def probe_web(platform, proxy_url, timeout_ms):
    """Return completed transfer time in milliseconds, or None on failure."""
    if not proxy_url:
        raise ValueError("a node-specific proxy is required")
    deadline = time.monotonic() + timeout_ms / 1000
    url = WEB_URLS[platform]
    user_agent = WIKIPEDIA_USER_AGENT if platform == "wikipedia" else DESKTOP_USER_AGENT
    page = download(url, proxy_url, deadline, keep_body=platform == "gemini", user_agent=user_agent)
    if page is None:
        return None
    elapsed, page_url, media_type, body = page
    final = urlsplit(page_url)
    if media_type != HTML_TYPE:
        return None
    if platform != "gemini":
        return elapsed if final.hostname == urlsplit(url).hostname and final.path == "/" else None
    if final.hostname != "gemini.google.com" or final.path.rstrip("/") != "/app":
        return None

    parser = GeminiBundle()
    parser.feed(body.decode("utf-8", errors="replace"))
    if parser.url is None:
        return None
    asset = download(parser.url, proxy_url, deadline)
    if asset is None:
        return None
    duration, asset_url, media_type, _ = asset
    if not asset_url.startswith(GEMINI_SCRIPT) or media_type not in JS_TYPES:
        return None
    return elapsed + duration

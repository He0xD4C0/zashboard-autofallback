"""验证节点评分和探测分派，无需连接线上内核。"""

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from panel import web_probe

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name, path=None):
    path = path or os.path.join(ROOT, "panel", "score.py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StabilityTests(unittest.TestCase):
    def setUp(self):
        self.score = load("score_stab")

    def test_single_sample_is_neutral(self):
        # 一次测量无法判断抖动；按中性（满分）处理，否则单采样运行总分上限只有 85
        self.assertEqual(self.score.stability_score([120.0]), 1.0)

    def test_no_sample_scores_zero(self):
        self.assertEqual(self.score.stability_score([]), 0.0)

    def test_stable_samples_score_one(self):
        self.assertEqual(self.score.stability_score([100.0, 100.0]), 1.0)

    def test_noisy_samples_score_lower(self):
        self.assertLess(self.score.stability_score([50.0, 150.0]), 1.0)


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.score = load("score_platform")

    def test_single_sample_can_reach_full_marks(self):
        cell = self.score.score_platform([100.0])
        self.assertEqual(cell["availability"], 1.0)
        self.assertEqual(cell["score"], 100.0)

    def test_connectivity_distinguishes_fast_and_slow_successful_probes(self):
        self.assertGreater(self.score.score_platform([127.0, 127.0])["score"],
                           self.score.score_platform([300.0, 300.0])["score"])
        self.assertEqual(self.score.score_platform([100.0, None])["score"], 50.0)

    def test_web_completion_time_and_failed_attempts_affect_score(self):
        fast = self.score.score_platform([2000.0, 2000.0], 5000)
        slow = self.score.score_platform([4000.0, 4000.0], 5000)
        partial = self.score.score_platform([2000.0, None], 5000)
        self.assertGreater(fast["score"], slow["score"])
        self.assertGreater(slow["score"], partial["score"])
        self.assertEqual(partial["samples"], [2000.0, None])
        self.assertEqual(self.score.score_platform([None, None], 5000)["score"], 0)

    def test_web_samples_use_each_nodes_proxy_and_connectivity_uses_isolated_controller(self):
        proxies = {"fast": "http://127.0.0.1:10001", "slow": "http://127.0.0.1:10002"}
        controller = "http://127.0.0.1:10000"
        args = SimpleNamespace(samples=2, threads=2, timeout=6000, web_timeout=15000)

        def download(platform, proxy, timeout):
            self.assertIn(platform, ("gemini", "wikipedia"))
            self.assertEqual(timeout, 15000)
            return {proxies["fast"]: 2000, proxies["slow"]: 4000}[proxy]

        with (
            patch.object(self.score, "scoring_kernel", return_value=nullcontext((controller, proxies))),
            patch.object(self.score.web_probe, "probe_web", side_effect=download),
            patch.object(self.score, "probe", return_value=100) as probe,
        ):
            raw = self.score.measure(list(proxies), ["gstatic", "gemini", "wikipedia"], args, "test")
        self.assertGreater(raw["fast"]["gemini"]["score"], raw["slow"]["gemini"]["score"])
        self.assertEqual(raw["fast"]["wikipedia"], self.score.score_platform([2000, 2000], 1500))
        self.assertEqual(raw["slow"]["wikipedia"], self.score.score_platform([4000, 4000], 1500))
        self.assertEqual(probe.call_count, 4)
        self.assertTrue(all(call.args[-1] == controller for call in probe.call_args_list))


class SitePlatformTests(unittest.TestCase):
    def test_site_platform_follows_env(self):
        os.environ.pop("MIHOMO_SITE_HEALTH_URL", None)
        self.assertNotIn("site", load("score_no_site").PLATFORMS)
        os.environ["MIHOMO_SITE_HEALTH_URL"] = "https://panel.example.com/"
        self.assertIn("site", load("score_with_site").PLATFORMS)
        os.environ.pop("MIHOMO_SITE_HEALTH_URL", None)


class WebProbeTests(unittest.TestCase):
    def test_wikipedia_uses_an_identifiable_user_agent_and_requires_success(self):
        url = web_probe.WEB_URLS["wikipedia"]
        for status, expected in ((200, 750), (403, None)):
            with self.subTest(status=status):
                response = SimpleNamespace(returncode=0, stdout=b"",
                                           stderr=f"{status}\t0.750\t29095\ttext/html\t{url}".encode())
                with patch.object(web_probe.subprocess, "run", return_value=response) as run:
                    self.assertEqual(web_probe.probe_web("wikipedia", "http://127.0.0.1:10000", 15000), expected)
                command = run.call_args.args[0]
                self.assertEqual(command[command.index("--user-agent") + 1], web_probe.WIKIPEDIA_USER_AGENT)
                self.assertEqual(command[-1], url)

    def test_wikipedia_rejects_unexpected_page_or_incomplete_content(self):
        url = web_probe.WEB_URLS["wikipedia"]
        cases = [
            ("https://example.org/", "text/html", 29095),
            (url + "login", "text/html", 29095),
            (url, "application/json", 29095),
            (url, "text/html", 256),
            (url, "text/html", web_probe.MAX_BODY_BYTES + 1),
        ]
        for final_url, media_type, size in cases:
            with self.subTest(final_url=final_url, media_type=media_type, size=size):
                response = SimpleNamespace(returncode=0, stdout=b"",
                                           stderr=f"200\t0.750\t{size}\t{media_type}\t{final_url}".encode())
                with patch.object(web_probe.subprocess, "run", return_value=response):
                    self.assertIsNone(web_probe.probe_web("wikipedia", "http://127.0.0.1:10000", 15000))

    def test_wikipedia_treats_a_timeout_as_a_failed_sample(self):
        timeout = web_probe.subprocess.TimeoutExpired("curl", 15)
        with patch.object(web_probe.subprocess, "run", side_effect=timeout):
            self.assertIsNone(web_probe.probe_web("wikipedia", "http://127.0.0.1:10000", 15000))

    def test_gemini_waits_for_the_page_and_referenced_bundle(self):
        proxy = "http://127.0.0.1:10000"
        bundle = web_probe.GEMINI_SCRIPT + "fixture"
        page = f'<link rel="preload" as="script" href="{bundle}">'.encode()
        replies = [
            SimpleNamespace(returncode=0, stdout=page,
                            stderr=b"200\t1.250\t120000\ttext/html\thttps://gemini.google.com/app"),
            SimpleNamespace(returncode=0, stdout=b"",
                            stderr=f"200\t0.750\t57000\ttext/javascript\t{bundle}".encode()),
        ]
        with patch.object(web_probe.subprocess, "run", side_effect=replies) as run:
            self.assertEqual(web_probe.probe_web("gemini", proxy, 15000), 2000)
        self.assertEqual([call.args[0][-1] for call in run.call_args_list],
                         [web_probe.WEB_URLS["gemini"], bundle])
        self.assertTrue(all(proxy in call.args[0] for call in run.call_args_list))

    def test_gemini_rejects_redirects_to_login(self):
        response = SimpleNamespace(returncode=0, stdout=b"",
                                   stderr=b"200\t1.250\t120000\ttext/html\thttps://accounts.google.com/")
        with patch.object(web_probe.subprocess, "run", return_value=response) as run:
            self.assertIsNone(web_probe.probe_web("gemini", "http://127.0.0.1:10000", 15000))
        run.assert_called_once()


class PurityWeightTests(unittest.TestCase):
    def test_scoring_uses_the_published_weights(self):
        score = load("score_weights")
        cases = (
            ("gstatic", {"node": {"purity": 0.0}}, 0.10, 90.0),
            ("gstatic,ai", {"node": {"purity": 0.0}}, 0.10, 90.0),
            ("all", {"node": {"purity": 0.0}}, 0.10, 90.0),
            ("gstatic", {}, 0.0, 100.0),
        )
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "scores.json"
            for platforms, purity, weight, overall in cases:
                args = ["score.py", "--platforms", platforms, "--json", str(output)]
                with self.subTest(platforms=platforms, purity=purity):
                    with (
                        patch.object(sys, "argv", args),
                        patch.multiple(
                            score, PURITY_WEIGHT=0.10, _secret=lambda: "test",
                            nodes=lambda _: ["node"],
                            measure=lambda _, chosen, *_args: {
                                "node": {key: score.score_platform([50.0]) for key in chosen},
                            },
                            load_purity=lambda: purity,
                        ),
                        redirect_stdout(io.StringIO()),
                        redirect_stderr(io.StringIO()),
                    ):
                        self.assertEqual(score.main(), 0)
                    data = json.loads(output.read_text())
                    self.assertEqual(data["purity_weight"], weight)
                    self.assertAlmostEqual(sum(data["platforms"].values()) + weight, 1.0, places=5)
                    self.assertEqual(data["nodes"]["node"]["overall"], overall)


if __name__ == "__main__":
    unittest.main()

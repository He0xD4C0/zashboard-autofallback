"""Regression checks for read-only observations of Mihomo's fallback state."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from tools import watchdog

HEALTH_URL = "https://health.example.test/"


class WatchdogTests(unittest.TestCase):
    def record(self, filename, selected, previous_alive=True, selected_alive=True):
        def proxy(alive):
            return {"extra": {HEALTH_URL: {"alive": alive}}} if alive is not None else {"alive": True}

        proxies = {
            "Exit": {"type": "Fallback", "now": selected, "testUrl": HEALTH_URL},
            "primary": proxy(previous_alive),
            "backup": proxy(selected_alive),
            "ordinary": {"type": "Selector", "now": "DIRECT"},
        }
        with (
            patch.object(watchdog, "RUN_LOG", filename),
            patch.object(watchdog, "read_proxies", return_value=proxies),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(watchdog.main(), 0)
        events = [json.loads(line) for line in filename.read_text().splitlines()]
        self.assertEqual(events[-1]["status"], "summary")
        self.assertEqual(events[-1]["groups"], 1)
        return events[-2]

    def test_only_reads_the_controller_snapshot(self):
        opener = Mock()
        opener.open.return_value = io.BytesIO(b'{"proxies": {}}')
        with (
            patch.object(watchdog, "secret", return_value="test-secret"),
            patch.object(watchdog.urllib.request, "build_opener", return_value=opener),
        ):
            self.assertEqual(watchdog.read_proxies(), {})
        opener.open.assert_called_once()
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertTrue(request.full_url.endswith("/proxies"))

    def test_records_previous_and_selected_from_consecutive_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = Path(directory) / "run.log"
            first = self.record(journal, "primary")
            self.assertNotIn("action", first)
            event = self.record(journal, "backup", previous_alive=False)
            self.assertEqual((event["status"], event["ok"], event["targets"]), ("healthy", 1, 1))
            self.assertEqual((event["action"], event["previous"], event["selected"]),
                             ("selection-changed", "primary", "backup"))
            self.assertIs(event["previousProbeAlive"], False)
            self.assertNotIn("action", self.record(journal, "backup"))

    def test_does_not_infer_probe_health_from_generic_proxy_status(self):
        with tempfile.TemporaryDirectory() as directory:
            event = self.record(Path(directory) / "run.log", "backup", selected_alive=None)
            self.assertEqual(event["status"], "unmeasured")
            self.assertNotIn("ok", event)

    def test_reports_rejected_exit_as_degraded(self):
        with tempfile.TemporaryDirectory() as directory:
            event = self.record(Path(directory) / "run.log", "REJECT")
            self.assertEqual(event["status"], "degraded")

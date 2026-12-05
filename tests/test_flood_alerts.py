"""Tests for scripts/flood_alerts.py (stdlib unittest)."""

import csv
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import flood_alerts as fa  # noqa: E402

NOW = datetime(2027, 4, 2, 15, 0, tzinfo=timezone.utc)
STAGES = {"action": 18.0, "minor": 25.0, "moderate": 27.0, "major": 28.0}


def gauge(status, stage, gid="05398000", name="Wisconsin River at Rothschild", **extra):
    return {"id": gid, "name": name, "short_name": "WI River — Rothschild", "flood_stages": STAGES,
            "flood_status": status, "current": {"gage_height_ft": stage}, **extra}


def payload(*gauges, at=NOW):
    return {"generated_at": at.isoformat(), "gauges": list(gauges)}


class Deciding(unittest.TestCase):
    def step(self, state, status, stage, hours=0, **extra):
        when = NOW + timedelta(hours=hours)
        return fa.decide(payload(gauge(status, stage, **extra), at=when), state, when)

    def seeded(self, status="normal", stage=12.0):
        _, state = self.step({}, status, stage)
        return state

    def test_first_run_records_without_alerting(self):
        events, state = self.step({}, "minor", 25.4)
        self.assertEqual(events, [])
        self.assertEqual(state["gauges"]["05398000"]["alerted"], "minor")

    def test_each_higher_level_alerts_once(self):
        state = self.seeded()
        seen = []
        for hours, (status, stage) in enumerate([("action", 18.2), ("action", 18.9), ("minor", 25.1),
                                                 ("minor", 25.6), ("moderate", 27.2)], start=1):
            events, state = self.step(state, status, stage, hours)
            seen.append([e["level"] for e in events])
        self.assertEqual(seen, [["action"], [], ["minor"], [], ["moderate"]])

    def test_hovering_at_a_threshold_alerts_once(self):
        state = self.seeded()
        count = 0
        for hours in range(1, 13):
            status, stage = ("action", 18.05) if hours % 2 else ("normal", 17.95)
            events, state = self.step(state, status, stage, hours)
            count += len(events)
        self.assertEqual(count, 1)

    def test_all_clear_after_six_calm_hours_only_if_it_flooded(self):
        state = self.seeded()
        _, state = self.step(state, "minor", 25.3, 1)
        events, state = self.step(state, "normal", 17.0, 10)
        self.assertEqual(events, [])                      # calm clock starts
        events, state = self.step(state, "normal", 16.5, 14)
        self.assertEqual(events, [])                      # four hours: not yet
        events, state = self.step(state, "normal", 16.0, 16.5)
        self.assertEqual([e["kind"] for e in events], ["clear"])
        self.assertEqual(state["gauges"]["05398000"], {"alerted": "normal"})
        # A new rise after the reset alerts again.
        events, _ = self.step(state, "action", 18.4, 30)
        self.assertEqual([e["level"] for e in events], ["action"])

    def test_action_only_episode_ends_quietly(self):
        state = self.seeded()
        _, state = self.step(state, "action", 18.3, 1)
        _, state = self.step(state, "normal", 17.0, 5)
        events, state = self.step(state, "normal", 16.0, 12)
        self.assertEqual(events, [])
        self.assertEqual(state["gauges"]["05398000"]["alerted"], "normal")

    def test_stale_payload_decides_nothing(self):
        state = self.seeded()
        old = NOW - timedelta(hours=5)
        events, after = fa.decide(payload(gauge("major", 29.0), at=old), state, NOW)
        self.assertEqual(events, [])
        self.assertIs(after, state)

    def test_gauges_without_thresholds_or_readings_are_ignored(self):
        state = self.seeded()
        bare = {"id": "05398100", "name": "Mosinee", "flood_stages": None, "flood_status": "normal",
                "current": {"gage_height_ft": 12.0}}
        blank = gauge("major", None, gid="04074950")
        events, _ = fa.decide(payload(bare, blank), state, NOW)
        self.assertEqual(events, [])


class Composing(unittest.TestCase):
    def rise(self, status, stage, **extra):
        return {"kind": "rise", "level": status, "gauge": gauge(status, stage, **extra)}

    def test_single_flood_alert(self):
        crest = {"peak_stage": 26.4, "peak_time": "2027-04-04T18:00:00Z"}
        msg = fa.compose([self.rise("minor", 25.12, nws_forecast=crest)])
        self.assertEqual(msg["subject"], "Flood alert: Wisconsin River at Rothschild reaches minor flood stage")
        self.assertIn("is at 25.12 ft and has reached minor flood stage (25 ft).", msg["text"])
        self.assertIn("forecasts a crest of 26.4 ft on Sunday, Apr 4.", msg["text"])
        self.assertIn("Never drive or walk through flood water.", msg["text"])

    def test_action_stage_is_a_watch_not_a_flood_alert(self):
        msg = fa.compose([self.rise("action", 18.2)])
        self.assertTrue(msg["subject"].startswith("River watch: "))

    def test_several_rivers_share_one_email_worst_first(self):
        events = [self.rise("action", 18.2),
                  {"kind": "rise", "level": "moderate",
                   "gauge": gauge("moderate", 27.3, gid="05396000", name="Big Rib River at Rib Falls")}]
        msg = fa.compose(events)
        self.assertEqual(msg["subject"], "Flood alert: 2 central Wisconsin rivers rising")
        self.assertLess(msg["text"].index("Big Rib"), msg["text"].index("Rothschild"))

    def test_all_clear(self):
        msg = fa.compose([{"kind": "clear", "level": "minor", "gauge": gauge("normal", 16.02)}])
        self.assertEqual(msg["subject"], "All clear: Wisconsin River at Rothschild back to normal")
        self.assertNotIn("Never drive", msg["text"])

    def test_links_are_full_https_anchors(self):
        msg = fa.compose([self.rise("minor", 25.12)])
        self.assertIn('<a href="https://rowanflynnpilot.github.io/wpr-river-conditions/#gauge-05398000">', msg["html"])
        self.assertIn('<a href="https://water.noaa.gov/wfo/grb">National Weather Service</a>', msg["html"])
        self.assertNotIn("google.com/url", msg["html"])
        self.assertIn("https://rowanflynnpilot.github.io/wpr-river-conditions/#gauge-05398000", msg["text"])

    def test_names_are_escaped_in_html(self):
        msg = fa.compose([self.rise("minor", 25.1, name="Smith & Sons <Creek>")])
        self.assertIn("Smith &amp; Sons &lt;Creek&gt;", msg["html"])

    def test_nothing_to_say(self):
        self.assertIsNone(fa.compose([]))


class Running(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fa.run(payload(gauge("normal", 12.0)), self.root, NOW)      # first run: seed

    def state(self):
        return json.loads((self.root / "alerts/state.json").read_text(encoding="utf-8"))["gauges"]["05398000"]

    def log(self):
        with (self.root / "alerts/log.csv").open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def rise(self, sender, hours=1, **kw):
        when = NOW + timedelta(hours=hours)
        return fa.run(payload(gauge("minor", 25.2), at=when), self.root, when, sender=sender, **kw)

    def test_sent_alert_moves_state_and_is_logged(self):
        sent = []
        self.rise(lambda m: (sent.append(m["subject"]) or True, "HTTP 201"))
        self.assertEqual(len(sent), 1)
        self.assertEqual(self.state()["alerted"], "minor")
        self.assertEqual((self.log()[0]["sent"], self.log()[0]["gauges"]), ("yes", "05398000"))
        # Next run at the same level: nothing more to send.
        self.assertIsNone(self.rise(lambda m: self.fail("sent twice"), hours=2))

    def test_failed_send_is_retried_next_run(self):
        self.rise(lambda m: (False, "HTTP 500"))
        self.assertEqual(self.state()["alerted"], "normal")
        sent = []
        self.rise(lambda m: (sent.append(1) or True, "HTTP 201"), hours=2)
        self.assertEqual(sent, [1])
        self.assertEqual([r["sent"] for r in self.log()], ["no", "yes"])

    def test_without_a_provider_it_logs_and_moves_on(self):
        self.rise(fa.send)
        self.assertEqual(self.state()["alerted"], "minor")
        self.assertEqual((self.log()[0]["sent"], self.log()[0]["detail"]), ("no", "no provider configured"))

    def test_dry_run_writes_nothing(self):
        before = (self.root / "alerts/state.json").read_bytes()
        message = self.rise(lambda m: self.fail("sent in a dry run"), dry_run=True)
        self.assertIsNotNone(message)
        self.assertEqual((self.root / "alerts/state.json").read_bytes(), before)
        self.assertFalse((self.root / "alerts/log.csv").exists())


if __name__ == "__main__":
    unittest.main()

"""Tests for scripts/archive_history.py (stdlib unittest)."""

import csv
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import archive_history as a  # noqa: E402


def payload(history=None, forecast=None, reservoirs=None, flow=100.0,
            generated_at="2026-11-22T18:00:00+00:00"):
    return {
        "generated_at": generated_at,
        "gauges": [{
            "id": "05398000",
            "current": {"streamflow_cfs": flow},
            "history": history or [],
            "nwm_forecast": forecast,
        }],
        "reservoirs": reservoirs or [],
    }


def point(ts, height=1.0, flow=100.0):
    return {"timestamp": ts, "gage_height_ft": height, "streamflow_cfs": flow}


def rows(root, relative):
    with (Path(root) / relative).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class Archive(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_running_twice_changes_nothing(self):
        data = payload(history=[point("2026-11-22T16:00:00+00:00"), point("2026-11-22T14:00:00+00:00")])
        self.assertEqual(a.archive(data, self.root)["readings"], 2)
        before = (self.root / "readings/2026-11.csv").read_bytes()
        self.assertEqual(a.archive(data, self.root)["readings"], 0)
        self.assertEqual((self.root / "readings/2026-11.csv").read_bytes(), before)

    def test_a_later_reading_in_the_same_bucket_replaces_the_earlier_one(self):
        a.archive(payload(history=[point("2026-11-22T16:05:00+00:00", flow=100.0)]), self.root)
        a.archive(payload(history=[point("2026-11-22T17:55:00+00:00", flow=140.0)]), self.root)
        archived = rows(self.root, "readings/2026-11.csv")
        self.assertEqual(len(archived), 1)
        self.assertEqual(archived[0]["bucket"], "2026-11-22T16:00Z")
        self.assertEqual(archived[0]["timestamp"], "2026-11-22T17:55Z")
        self.assertEqual(archived[0]["streamflow_cfs"], "140")

    def test_local_time_offsets_are_normalised_to_utc(self):
        a.archive(payload(history=[point("2026-11-22T10:00:00.000-06:00")]), self.root)
        self.assertEqual(rows(self.root, "readings/2026-11.csv")[0]["timestamp"], "2026-11-22T16:00Z")

    def test_readings_are_split_by_utc_month(self):
        a.archive(payload(history=[point("2026-11-30T23:00:00+00:00"), point("2026-12-01T01:00:00+00:00")]),
                  self.root)
        self.assertEqual(len(rows(self.root, "readings/2026-11.csv")), 1)
        self.assertEqual(len(rows(self.root, "readings/2026-12.csv")), 1)

    def test_empty_and_unparseable_points_are_skipped(self):
        data = payload(history=[
            point("2026-11-22T16:00:00+00:00", height=None, flow=None),
            point("not a time"),
            point("2026-11-22T16:00:00"),            # no timezone: can't place it
            point("2026-11-22T14:00:00+00:00", height=3.5, flow=None),
        ])
        self.assertEqual(a.archive(data, self.root)["readings"], 1)
        only = rows(self.root, "readings/2026-11.csv")[0]
        self.assertEqual((only["gage_height_ft"], only["streamflow_cfs"]), ("3.5", ""))

    def test_rows_stay_sorted_so_diffs_are_small(self):
        a.archive(payload(history=[point("2026-11-22T16:00:00+00:00")]), self.root)
        a.archive(payload(history=[point("2026-11-20T16:00:00+00:00")]), self.root)
        buckets = [r["bucket"] for r in rows(self.root, "readings/2026-11.csv")]
        self.assertEqual(buckets, sorted(buckets))

    def test_forecast_is_recorded_once_per_model_run(self):
        forecast = {"issued": "2026-11-22T15:00:00Z", "next24h_pct": -40, "horizon_h": 16,
                    "baseline": "observed"}
        a.archive(payload(forecast=forecast, flow=200.0), self.root)
        # A later scrape of the same model run must not overwrite the first.
        a.archive(payload(forecast=forecast, flow=150.0, generated_at="2026-11-22T18:30:00+00:00"), self.root)
        archived = rows(self.root, "forecasts/2026-11.csv")
        self.assertEqual(len(archived), 1)
        self.assertEqual(archived[0]["observed_cfs"], "200")
        self.assertEqual(archived[0]["forecast_cfs"], "120")
        self.assertEqual(archived[0]["archived_at"], "2026-11-22T18:00Z")

    def test_carried_forward_forecasts_are_not_archived(self):
        forecast = {"issued": "2026-11-22T09:00:00Z", "next24h_pct": 10, "horizon_h": 8,
                    "baseline": "observed", "carried_forward": True}
        self.assertEqual(a.archive(payload(forecast=forecast), self.root)["forecasts"], 0)

    def test_model_baseline_forecast_has_no_absolute_flow(self):
        forecast = {"issued": "2026-11-22T15:00:00Z", "next24h_pct": 9, "horizon_h": 15, "baseline": "model"}
        a.archive(payload(forecast=forecast, flow=None), self.root)
        self.assertEqual(rows(self.root, "forecasts/2026-11.csv")[0]["forecast_cfs"], "")

    def test_reservoirs_keep_one_row_per_day(self):
        def res(level):
            return [{"slug": "rainbow", "has_data": True, "feet_below_max": level,
                     "last_updated": "2026-11-22T18:00:00+00:00"},
                    {"slug": "lake-wausau", "has_data": False, "feet_below_max": None, "last_updated": None}]
        a.archive(payload(reservoirs=res(-5.61)), self.root)
        a.archive(payload(reservoirs=res(-5.58)), self.root)
        archived = rows(self.root, "reservoirs/2026.csv")
        self.assertEqual(archived, [{"date": "2026-11-22", "slug": "rainbow", "feet_below_max": "-5.58"}])

    def test_snowpack_keeps_one_row_per_basin_per_analysis_day(self):
        def snow(swe):
            data = payload()
            data["snowpack"] = {"valid": "2027-01-15T12:00:00+00:00", "basins": [
                {"key": "wolf", "swe_in": swe, "depth_in": 14},
                {"key": "wausau", "swe_in": None, "depth_in": None}]}
            return data
        self.assertEqual(a.archive(snow(2.4), self.root)["snowpack"], 1)
        self.assertEqual(a.archive(snow(2.4), self.root)["snowpack"], 0)
        self.assertEqual(rows(self.root, "snowpack/2027.csv"),
                         [{"date": "2027-01-15", "basin": "wolf", "swe_in": "2.4", "depth_in": "14"}])

    def test_payload_without_snowpack_archives_none(self):
        data = payload()
        data["snowpack"] = None
        self.assertEqual(a.archive(data, self.root)["snowpack"], 0)

    def test_manifest_lists_what_exists(self):
        a.archive(payload(history=[point("2026-11-22T16:00:00+00:00")]), self.root)
        manifest = json.loads((self.root / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["readings"], ["2026-11"])
        self.assertEqual(manifest["forecasts"], [])
        self.assertEqual(manifest["fields"]["readings"], a.READING_FIELDS)

    def test_number_formatting(self):
        self.assertEqual([a._num(v) for v in (936.0, 13.79, 0, None, 6.6)], ["936", "13.79", "0", "", "6.6"])


class DailyHistory(unittest.TestCase):
    NOW = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def day_of_readings(self, day="2026-12-03", flow=100.0, hours=range(7, 30, 2)):
        # 07:00Z on the day to 05:00Z the next: one full Central-time day.
        start = datetime.fromisoformat(f"{day}T00:00:00+00:00")
        return [point((start + timedelta(hours=h)).isoformat(), height=2.0 + h / 100, flow=flow + h)
                for h in hours]

    def test_days_are_central_time_and_carry_mean_and_high(self):
        a.archive(payload(history=self.day_of_readings()), self.root)
        a.write_daily(self.root, now=self.NOW)
        only = rows(self.root, "daily/05398000.csv")
        self.assertEqual([r["date"] for r in only], ["2026-12-03"])
        self.assertEqual((only[0]["n"], only[0]["flow_cfs"], only[0]["flow_max_cfs"]), ("12", "118", "129"))
        self.assertEqual((only[0]["stage_ft"], only[0]["stage_max_ft"], only[0]["flow_source"]),
                         ("2.18", "2.29", "archive"))

    def test_usgs_daily_mean_replaces_our_flow_but_keeps_our_stage(self):
        a.archive(payload(history=self.day_of_readings()), self.root)
        a.write_daily(self.root, {"05398000": {"2026-12-03": 121.0, "2026-06-01": 900.0}}, self.NOW)
        by_date = {r["date"]: r for r in rows(self.root, "daily/05398000.csv")}
        self.assertEqual((by_date["2026-12-03"]["flow_cfs"], by_date["2026-12-03"]["flow_source"]), ("121", "usgs"))
        self.assertEqual(by_date["2026-12-03"]["stage_ft"], "2.18")
        self.assertEqual((by_date["2026-06-01"]["flow_cfs"], by_date["2026-06-01"]["stage_ft"]), ("900", ""))

    def test_usgs_values_survive_later_runs_and_nothing_is_rewritten(self):
        a.archive(payload(history=self.day_of_readings()), self.root)
        self.assertEqual(a.write_daily(self.root, {"05398000": {"2026-12-03": 121.0}}, self.NOW), 1)
        before = (self.root / "daily/05398000.csv").read_bytes()
        self.assertEqual(a.write_daily(self.root, None, self.NOW), 0)
        self.assertEqual((self.root / "daily/05398000.csv").read_bytes(), before)

    def test_rows_older_than_the_window_are_dropped(self):
        a.write_daily(self.root, {"05398000": {"2025-01-01": 5.0, "2026-12-01": 7.0}}, self.NOW)
        self.assertEqual([r["date"] for r in rows(self.root, "daily/05398000.csv")], ["2026-12-01"])

    def test_usgs_features_are_filtered_to_daily_mean_flow(self):
        def feature(site, code, stat, day, value):
            return {"properties": {"monitoring_location_id": site, "parameter_code": code,
                                   "statistic_id": stat, "time": day, "value": value}}
        parsed = a.parse_usgs_daily([
            feature("USGS-05398000", "00060", "00003", "2026-12-04", "2200"),
            feature("USGS-05398000", "00060", "00001", "2026-12-04", "2480"),   # daily max: not wanted
            feature("USGS-05398000", "00065", "00003", "2026-12-04", "13.5"),   # stage: not wanted
            feature("USGS-05398000", "00060", "00003", "2026-12-03", None),
            feature("USGS-04074950", "00060", "00003", "2026-12-04", "462"),
        ])
        self.assertEqual(parsed, {"05398000": {"2026-12-04": 2200.0}, "04074950": {"2026-12-04": 462.0}})

    def test_backfill_runs_weekly_and_a_failure_is_retried_next_run(self):
        calls = []

        def fetch(ids):
            calls.append(ids)
            return {"05398000": {"2026-12-01": 7.0}} if len(calls) > 1 else None

        data = payload()
        a.update_daily(data, self.root, self.NOW, fetch)                       # fails: no marker written
        a.update_daily(data, self.root, self.NOW, fetch)                       # succeeds
        a.update_daily(data, self.root, self.NOW + timedelta(days=3), fetch)   # not due
        a.update_daily(data, self.root, self.NOW + timedelta(days=8), fetch)   # due again
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0], ["05398000"])

    def test_a_crashing_fetch_does_not_stop_the_archive(self):
        def boom(ids):
            raise OSError("network down")
        a.archive(payload(history=self.day_of_readings()), self.root)
        self.assertEqual(a.update_daily(payload(), self.root, self.NOW, boom), 1)


class ForecastSkill(unittest.TestCase):
    """Each case archives forecasts made every two hours, then the readings
    that arrived four hours after each one."""

    NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_case(self, n, start_flow, forecast_pct, actual_flow, days_ago=1):
        base = self.NOW - timedelta(days=days_ago, hours=2 * n)
        for i in range(n):
            made = base + timedelta(hours=2 * i)
            forecast = {"issued": made.isoformat(), "next24h_pct": forecast_pct, "horizon_h": 4,
                        "baseline": "observed"}
            a.archive(payload(forecast=forecast, flow=start_flow, generated_at=made.isoformat(),
                              history=[point((made + timedelta(hours=4)).isoformat(), flow=actual_flow)]),
                      self.root)
        return a.score_forecasts(self.root, self.NOW).get("05398000")

    def test_accurate_forecast_is_trusted(self):
        # Forecast 110, river went to 108; "no change" would have said 100.
        skill = self.run_case(24, 100.0, 10, 108.0)
        self.assertEqual((skill["n"], skill["trusted"]), (24, True))
        self.assertEqual((skill["model_err_pct"], skill["persistence_err_pct"]), (1.9, 7.4))

    def test_forecast_worse_than_no_change_is_not_trusted(self):
        # Forecast a 40% drop that never came: the pattern seen on most gauges.
        skill = self.run_case(24, 100.0, -40, 101.0)
        self.assertFalse(skill["trusted"])
        self.assertEqual((skill["model_err_pct"], skill["persistence_err_pct"]), (40.6, 1.0))

    def test_close_to_no_change_but_inaccurate_is_not_trusted(self):
        # Both miss a big rise by about half: beating a bad baseline is not enough.
        self.assertFalse(self.run_case(24, 100.0, 5, 200.0)["trusted"])

    def test_too_few_checks_is_not_trusted(self):
        skill = self.run_case(a.SKILL_MIN_SAMPLES - 1, 100.0, 10, 108.0)
        self.assertFalse(skill["trusted"])

    def test_old_forecasts_drop_out_of_the_window(self):
        self.assertIsNone(self.run_case(24, 100.0, 10, 108.0, days_ago=a.SKILL_WINDOW_DAYS + 3))

    def test_forecast_whose_horizon_has_not_arrived_is_not_scored(self):
        forecast = {"issued": "2026-12-05T10:00:00Z", "next24h_pct": 10, "horizon_h": 16, "baseline": "observed"}
        a.archive(payload(forecast=forecast, generated_at="2026-12-05T10:00:00+00:00"), self.root)
        self.assertEqual(a.score_forecasts(self.root, self.NOW), {})

    def test_skill_file_is_only_rewritten_when_scores_change(self):
        self.run_case(24, 100.0, 10, 108.0)
        path = self.root / "forecast-skill.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(doc["gauges"]["05398000"]["trusted"])
        before = path.read_bytes()
        a.write_skill(self.root, self.NOW + timedelta(minutes=30))
        self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

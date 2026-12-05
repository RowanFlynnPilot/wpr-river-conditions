#!/usr/bin/env python3
"""
Merge the current river-data.json into the long-term archive.

The widget's payload only carries seven days of history. This keeps
everything, as small CSV files on the repo's `data` branch:

  readings/YYYY-MM.csv    one row per gauge per 2-hour bucket
  forecasts/YYYY-MM.csv   one row per gauge per model run: what the National
                          Water Model predicted, and the flow when it did
  reservoirs/YYYY.csv     one row per reservoir per day (feet below maximum)
  snowpack/YYYY.csv       one row per basin per day: snow water equivalent and
                          depth from NOAA's snow analysis
  manifest.json           what exists, for anything that reads the archive
  daily/<gauge>.csv       one row per day per gauge, a year deep: what the
                          widget's 90-day and 1-year charts read. Daily mean
                          flow comes from USGS where it publishes one; stage,
                          and the daily highs, come from the readings above
  forecast-skill.json     how the archived forecasts compared with what the
                          gauges then read; the scraper uses it to decide
                          which gauges may show a forecast

Merging is idempotent: running it twice on the same payload changes nothing,
and because each run re-reads the payload's seven days of history, gaps of up
to a week between runs are filled in afterwards.

Usage: python scripts/archive_history.py <archive-dir> [payload.json]
Stdlib only, like the scraper.
"""

import csv
import json
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

READING_FIELDS = ["bucket", "gauge_id", "timestamp", "gage_height_ft", "streamflow_cfs"]
FORECAST_FIELDS = ["issued", "gauge_id", "archived_at", "observed_cfs", "horizon_h",
                   "forecast_pct", "forecast_cfs", "baseline"]
RESERVOIR_FIELDS = ["date", "slug", "feet_below_max"]
SNOWPACK_FIELDS = ["date", "basin", "swe_in", "depth_in"]
DAILY_FIELDS = ["date", "flow_cfs", "flow_max_cfs", "stage_ft", "stage_max_ft", "n", "flow_source"]

# Days are Central Standard Time all year: an hour's slip in summer makes no
# visible difference to a daily mean, and a fixed offset needs no tz database.
LOCAL_DAY = timezone(timedelta(hours=-6))
# How far back the daily files reach, and how often USGS is asked again
# (it revises provisional daily values, and fills days this archive missed).
DAILY_KEEP_DAYS = 400
BACKFILL_EVERY_DAYS = 7

BUCKET_HOURS = 2

# Forecast scoring. A forecast earns its place on a gauge card only when it
# has been checked often enough, is accurate in absolute terms, and is not
# clearly worse than assuming the river stays where it is.
SKILL_WINDOW_DAYS = 30
SKILL_MIN_SAMPLES = 20
SKILL_MAX_ERROR_PCT = 20
SKILL_MARGIN_PCT = 5


def _utc(ts: str | None) -> datetime | None:
    """Parse an ISO timestamp to an aware UTC datetime (None if unusable)."""
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%MZ")


def _bucket(dt: datetime) -> str:
    """Start of the 2-hour UTC bucket a reading falls in. The scraper keeps
    the latest reading per bucket, so the newest bucket's reading changes
    from run to run — keying on the bucket lets a later run replace it."""
    return _stamp(dt.replace(hour=dt.hour // BUCKET_HOURS * BUCKET_HOURS, minute=0, second=0, microsecond=0))


def _num(value) -> str:
    """Compact number for a CSV cell: 936.0 -> "936", 13.79 -> "13.79"."""
    if value is None:
        return ""
    text = repr(float(value))
    return text[:-2] if text.endswith(".0") else text


def _read(path: Path, key_fields: list[str]) -> dict[tuple, dict]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as fh:
        return {tuple(row[k] for k in key_fields): row for row in csv.DictReader(fh)}


def _write(path: Path, fields: list[str], rows: dict[tuple, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for key in sorted(rows):
            writer.writerow({f: rows[key].get(f, "") for f in fields})


def _merge(root: Path, folder: str, fields: list[str], key_fields: list[str],
           new_rows: list[dict], period_len: int, keep_existing: bool = False) -> int:
    """Merge rows into per-period files (period = the key's leading
    characters: 7 for a month, 4 for a year). Returns rows added or changed.
    With keep_existing, a row already archived under the same key is left
    alone rather than replaced."""
    by_period: dict[str, list[dict]] = {}
    for row in new_rows:
        by_period.setdefault(row[key_fields[0]][:period_len], []).append(row)

    changed = 0
    for period, rows in by_period.items():
        path = root / folder / f"{period}.csv"
        existing = _read(path, key_fields)
        before = changed
        for row in rows:
            key = tuple(row[k] for k in key_fields)
            clean = {f: row.get(f, "") for f in fields}
            if keep_existing and key in existing:
                continue
            if existing.get(key) != clean:
                existing[key] = clean
                changed += 1
        if changed != before:
            _write(path, fields, existing)
    return changed


def reading_rows(payload: dict) -> list[dict]:
    rows = []
    for gauge in payload.get("gauges") or []:
        for point in gauge.get("history") or []:
            dt = _utc(point.get("timestamp"))
            height, flow = point.get("gage_height_ft"), point.get("streamflow_cfs")
            if dt is None or (height is None and flow is None):
                continue
            rows.append({
                "bucket": _bucket(dt), "gauge_id": gauge["id"], "timestamp": _stamp(dt),
                "gage_height_ft": _num(height), "streamflow_cfs": _num(flow),
            })
    return rows


def forecast_rows(payload: dict) -> list[dict]:
    """One row per gauge per model run. Carried-forward forecasts are
    skipped: they repeat an earlier run against a later observation."""
    archived_at = _utc(payload.get("generated_at"))
    rows = []
    for gauge in payload.get("gauges") or []:
        fc = gauge.get("nwm_forecast") or {}
        issued = _utc(fc.get("issued"))
        pct = fc.get("next24h_pct")
        if issued is None or pct is None or archived_at is None or fc.get("carried_forward"):
            continue
        observed = (gauge.get("current") or {}).get("streamflow_cfs")
        forecast_cfs = None
        if observed is not None and fc.get("baseline") == "observed":
            forecast_cfs = round(observed * (1 + pct / 100), 1)
        rows.append({
            "issued": _stamp(issued), "gauge_id": gauge["id"], "archived_at": _stamp(archived_at),
            "observed_cfs": _num(observed), "horizon_h": _num(fc.get("horizon_h")),
            "forecast_pct": _num(pct), "forecast_cfs": _num(forecast_cfs),
            "baseline": fc.get("baseline") or "",
        })
    return rows


def reservoir_rows(payload: dict) -> list[dict]:
    rows = []
    for res in payload.get("reservoirs") or []:
        updated = _utc(res.get("last_updated"))
        if not res.get("has_data") or res.get("feet_below_max") is None or updated is None:
            continue
        rows.append({"date": updated.strftime("%Y-%m-%d"), "slug": res["slug"],
                     "feet_below_max": _num(res["feet_below_max"])})
    return rows


def snowpack_rows(payload: dict) -> list[dict]:
    snow = payload.get("snowpack") or {}
    valid = _utc(snow.get("valid"))
    if valid is None:
        return []
    return [{"date": valid.strftime("%Y-%m-%d"), "basin": b["key"],
             "swe_in": _num(b.get("swe_in")), "depth_in": _num(b.get("depth_in"))}
            for b in snow.get("basins") or [] if b.get("swe_in") is not None]


def _parse_stamp(text: str) -> datetime | None:
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _read_all(root: Path, folder: str) -> list[dict]:
    rows = []
    for path in sorted((root / folder).glob("*.csv")) if (root / folder).exists() else []:
        with path.open(newline="", encoding="utf-8") as fh:
            rows.extend(csv.DictReader(fh))
    return rows


def score_forecasts(root: Path, now: datetime | None = None) -> dict:
    """
    Compare each archived forecast with the reading the gauge gave when the
    forecast's horizon arrived. For the same moments, also score the naive
    forecast "the flow stays as it is now". Errors are the median absolute
    percentage error over the last SKILL_WINDOW_DAYS.

    Returns {gauge_id: {n, model_err_pct, persistence_err_pct, trusted}}.
    """
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=SKILL_WINDOW_DAYS)

    observed: dict[tuple, float] = {}
    for row in _read_all(root, "readings"):
        if row.get("streamflow_cfs"):
            observed[(row["gauge_id"], row["bucket"])] = float(row["streamflow_cfs"])

    errors: dict[str, list[tuple[float, float]]] = {}
    for row in _read_all(root, "forecasts"):
        archived = _parse_stamp(row.get("archived_at"))
        if archived is None or archived < since:
            continue
        try:
            start, forecast = float(row["observed_cfs"]), float(row["forecast_cfs"])
            target = archived + timedelta(hours=float(row["horizon_h"]))
        except (KeyError, TypeError, ValueError):
            continue  # model-baseline rows have no absolute flow to check
        actual = observed.get((row["gauge_id"], _bucket(target)))
        if not actual or actual <= 0:
            continue  # horizon not reached yet, or no reading in that bucket
        errors.setdefault(row["gauge_id"], []).append(
            (abs(forecast - actual) / actual * 100, abs(start - actual) / actual * 100))

    skill = {}
    for gauge_id, pairs in sorted(errors.items()):
        model = statistics.median(p[0] for p in pairs)
        persistence = statistics.median(p[1] for p in pairs)
        skill[gauge_id] = {
            "n": len(pairs),
            "model_err_pct": round(model, 1),
            "persistence_err_pct": round(persistence, 1),
            "trusted": (len(pairs) >= SKILL_MIN_SAMPLES and model <= SKILL_MAX_ERROR_PCT
                        and model <= persistence + SKILL_MARGIN_PCT),
        }
    return skill


def write_skill(root: Path, now: datetime | None = None) -> dict:
    """Write forecast-skill.json, touching the file only when the scores
    change so an unchanged archive still produces no commit."""
    skill = score_forecasts(root, now)
    path = root / "forecast-skill.json"
    try:
        previous = json.loads(path.read_text(encoding="utf-8")).get("gauges")
    except (OSError, ValueError):
        previous = None
    if skill != previous:
        doc = {
            "updated": _stamp(now or datetime.now(timezone.utc)),
            "window_days": SKILL_WINDOW_DAYS,
            "rule": (f"trusted = at least {SKILL_MIN_SAMPLES} checked forecasts, median error at most "
                     f"{SKILL_MAX_ERROR_PCT}%, and no more than {SKILL_MARGIN_PCT} points worse than "
                     "assuming no change"),
            "gauges": skill,
        }
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return skill


def daily_from_readings(root: Path) -> dict[str, dict[str, dict]]:
    """{gauge_id: {date: row}} computed from the archived 2-hour readings."""
    groups: dict[tuple, dict[str, list[float]]] = {}
    for row in _read_all(root, "readings"):
        when = _parse_stamp(row.get("timestamp"))
        if when is None:
            continue
        day = when.astimezone(LOCAL_DAY).strftime("%Y-%m-%d")
        group = groups.setdefault((row["gauge_id"], day), {"flow": [], "stage": []})
        if row.get("streamflow_cfs"):
            group["flow"].append(float(row["streamflow_cfs"]))
        if row.get("gage_height_ft"):
            group["stage"].append(float(row["gage_height_ft"]))

    out: dict[str, dict[str, dict]] = {}
    for (gauge_id, day), g in groups.items():
        flow, stage = g["flow"], g["stage"]
        out.setdefault(gauge_id, {})[day] = {
            "date": day,
            "flow_cfs": _num(round(statistics.fmean(flow), 1)) if flow else "",
            "flow_max_cfs": _num(max(flow)) if flow else "",
            "stage_ft": _num(round(statistics.fmean(stage), 2)) if stage else "",
            "stage_max_ft": _num(max(stage)) if stage else "",
            "n": str(max(len(flow), len(stage))),
            "flow_source": "archive" if flow else "",
        }
    return out


def write_daily(root: Path, usgs_flow: dict[str, dict[str, float]] | None = None,
                now: datetime | None = None) -> int:
    """
    Rebuild daily/<gauge>.csv. Stage and the daily highs come from the
    archived readings. Daily mean flow is USGS's own published value where
    there is one (passed in as `usgs_flow`, or kept from the existing file),
    because it is computed from every reading rather than one every two
    hours. Returns the number of files written.
    """
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=DAILY_KEEP_DAYS)).astimezone(LOCAL_DAY).strftime("%Y-%m-%d")
    computed = daily_from_readings(root)
    usgs_flow = usgs_flow or {}
    folder = root / "daily"
    existing_ids = {p.stem for p in folder.glob("*.csv")} if folder.exists() else set()

    written = 0
    for gauge_id in sorted(set(computed) | set(usgs_flow) | existing_ids):
        path = folder / f"{gauge_id}.csv"
        existing = _read(path, ["date"])
        rows: dict[tuple, dict] = {}
        # Start from what is on file, so USGS values survive runs that
        # don't ask USGS again.
        for (day,), row in existing.items():
            rows[(day,)] = {f: row.get(f, "") for f in DAILY_FIELDS}
        for day, row in computed.get(gauge_id, {}).items():
            previous = rows.get((day,), {})
            merged = dict(row)
            if previous.get("flow_source") == "usgs":
                merged["flow_cfs"], merged["flow_source"] = previous["flow_cfs"], "usgs"
            rows[(day,)] = merged
        for day, value in usgs_flow.get(gauge_id, {}).items():
            row = rows.setdefault((day,), {f: "" for f in DAILY_FIELDS} | {"date": day, "n": "0"})
            row["flow_cfs"], row["flow_source"] = _num(value), "usgs"
        rows = {k: v for k, v in rows.items() if k[0] >= cutoff}
        if rows and rows != existing:
            _write(path, DAILY_FIELDS, rows)
            written += 1
    return written


def parse_usgs_daily(features: list[dict]) -> dict[str, dict[str, float]]:
    """USGS daily-values features -> {gauge_id: {date: mean flow in cfs}}."""
    out: dict[str, dict[str, float]] = {}
    for feature in features or []:
        props = feature.get("properties") or {}
        site = (props.get("monitoring_location_id") or "").removeprefix("USGS-")
        day = props.get("time") or ""
        if props.get("parameter_code") != "00060" or props.get("statistic_id") != "00003":
            continue
        try:
            value = float(props.get("value"))
        except (TypeError, ValueError):
            continue
        if site and len(day) == 10 and value >= 0:
            out.setdefault(site, {})[day] = value
    return out


def backfill_due(root: Path, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    try:
        last = _parse_stamp(json.loads((root / "daily" / "_backfill.json").read_text(encoding="utf-8"))["at"])
    except (OSError, ValueError, KeyError):
        return True
    return last is None or now - last >= timedelta(days=BACKFILL_EVERY_DAYS)


def fetch_usgs_daily(gauge_ids: list[str]) -> dict[str, dict[str, float]] | None:
    """A year of USGS daily mean flow for every gauge in one request. None
    on failure. Imports the scraper lazily for its USGS client."""
    import fetch_data  # noqa: PLC0415 (heavy; only needed here)

    features = fetch_data._fetch_ogc_items("daily", {
        "monitoring_location_id": ",".join(f"USGS-{g}" for g in gauge_ids),
        "parameter_code": "00060", "statistic_id": "00003", "time": f"P{DAILY_KEEP_DAYS}D",
        "properties": "monitoring_location_id,parameter_code,statistic_id,time,value",
    })
    return None if features is None else parse_usgs_daily(features)


def update_daily(payload: dict, root: Path, now: datetime | None = None, fetch=fetch_usgs_daily) -> int:
    """Rebuild the daily files, asking USGS for its daily values when the
    weekly backfill is due. A failed request is simply tried next run."""
    now = now or datetime.now(timezone.utc)
    usgs = None
    if backfill_due(root, now):
        ids = [g["id"] for g in payload.get("gauges") or []]
        try:
            usgs = fetch(ids) if ids else None
        except Exception as exc:  # network trouble must never stop the archive
            print(f"Daily backfill skipped: {exc}")
        if usgs:
            (root / "daily").mkdir(parents=True, exist_ok=True)
            (root / "daily" / "_backfill.json").write_text(
                json.dumps({"at": _stamp(now), "gauges": len(usgs)}) + "\n", encoding="utf-8")
    return write_daily(root, usgs, now)


def write_manifest(root: Path) -> None:
    def listing(folder):
        return sorted(p.stem for p in (root / folder).glob("*.csv")) if (root / folder).exists() else []

    manifest = {
        "updated": _stamp(datetime.now(timezone.utc)),
        "readings": listing("readings"),
        "forecasts": listing("forecasts"),
        "reservoirs": listing("reservoirs"),
        "snowpack": listing("snowpack"),
        "daily": listing("daily"),
        "bucket_hours": BUCKET_HOURS,
        "fields": {"readings": READING_FIELDS, "forecasts": FORECAST_FIELDS, "reservoirs": RESERVOIR_FIELDS,
                   "snowpack": SNOWPACK_FIELDS, "daily": DAILY_FIELDS},
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def archive(payload: dict, root: Path) -> dict:
    """Merge one payload into the archive. Returns rows added/changed per set."""
    changed = {
        "readings": _merge(root, "readings", READING_FIELDS, ["bucket", "gauge_id"], reading_rows(payload), 7),
        # First sighting of a model run wins: its observed flow is the one
        # nearest the run's issue time, which is what the forecast started from.
        "forecasts": _merge(root, "forecasts", FORECAST_FIELDS, ["issued", "gauge_id"],
                            forecast_rows(payload), 7, keep_existing=True),
        "reservoirs": _merge(root, "reservoirs", RESERVOIR_FIELDS, ["date", "slug"], reservoir_rows(payload), 4),
        "snowpack": _merge(root, "snowpack", SNOWPACK_FIELDS, ["date", "basin"], snowpack_rows(payload), 4),
    }
    if any(changed.values()):
        write_manifest(root)
    write_skill(root)
    return changed


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    payload_path = Path(sys.argv[2]) if len(sys.argv) > 2 else (
        Path(__file__).parent.parent / "src" / "data" / "river-data.json")
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    changed = archive(payload, root)
    daily = update_daily(payload, root)
    if daily:
        write_manifest(root)
        print(f"Daily history: {daily} gauge files updated")
    print("Archive: " + ", ".join(f"{n} {k}" for k, n in changed.items()) + " added or updated")
    skill = score_forecasts(root)
    trusted = sorted(g for g, s in skill.items() if s["trusted"])
    print(f"Forecast skill: {len(trusted)}/{len(skill)} gauges trusted" + (f" ({', '.join(trusted)})" if trusted else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())

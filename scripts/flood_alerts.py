#!/usr/bin/env python3
"""
Decide whether a flood alert should go out, write it, and send it.

Runs after each scrape, against the same archive directory as
archive_history.py (the repo's `data` branch), where it keeps:

  alerts/state.json   what each gauge was last alerted at
  alerts/log.csv      every alert composed, and whether it was sent

An alert goes out when a gauge climbs to a flood level it has not been
alerted at in the current episode (action stage, then minor, moderate and
major flooding). One email covers every gauge that crossed in that run. An
episode ends once the gauge has been back to normal for six hours; if it
reached flood stage, that sends an all-clear.

Sending needs a provider (see SENDERS). With none configured the alert is
composed and logged as not sent, which is how to watch what it would do
before switching it on.

Usage: python scripts/flood_alerts.py <archive-dir> [payload.json] [--dry-run]
Stdlib only, like the scraper.
"""

import csv
import html
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

RANK = {"normal": 0, "action": 1, "minor": 2, "moderate": 3, "major": 4}
LEVEL_TEXT = {
    "action": "action stage",
    "minor": "minor flood stage",
    "moderate": "moderate flood stage",
    "major": "major flood stage",
}
# The threshold in flood_stages that each status is measured against.
THRESHOLD_KEY = {"action": "action", "minor": "minor", "moderate": "moderate", "major": "major"}

MIN_LEVEL = os.environ.get("ALERT_MIN_LEVEL", "action")
# Readings older than this say nothing reliable about now.
MAX_PAYLOAD_AGE = timedelta(hours=3)
# A gauge hovering at a threshold flips status every reading. The episode
# only ends after this long back at normal, so it alerts once, not hourly.
CALM_BEFORE_RESET = timedelta(hours=6)

CENTRAL = timezone(timedelta(hours=-6))  # close enough for naming a day

WIDGET_URL = "https://rowanflynnpilot.github.io/wpr-river-conditions/"
NWS_URL = "https://water.noaa.gov/wfo/grb"
LOG_FIELDS = ["at", "kind", "gauges", "subject", "sent", "detail"]


def _parse(ts: str | None) -> datetime | None:
    try:
        dt = datetime.fromisoformat((ts or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo else None


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%MZ")


# ---------------------------------------------------------------------------
# Deciding
# ---------------------------------------------------------------------------

def decide(payload: dict, state: dict, now: datetime) -> tuple[list[dict], dict]:
    """
    Compare the payload with the saved state. Returns (events, new_state).
    Events are {"kind": "rise" | "clear", "gauge": <payload gauge>, "level"}.

    The very first run only records where things stand: switching alerts on
    in the middle of high water must not announce it as news.
    """
    generated = _parse(payload.get("generated_at"))
    if generated is None or now - generated > MAX_PAYLOAD_AGE:
        return [], state

    first_run = not state.get("gauges")
    gauges = dict(state.get("gauges") or {})
    events = []
    for gauge in payload.get("gauges") or []:
        status = gauge.get("flood_status")
        stage = (gauge.get("current") or {}).get("gage_height_ft")
        if not gauge.get("flood_stages") or status not in RANK or stage is None:
            continue  # no thresholds, or no reading to judge
        rank = RANK[status]
        entry = dict(gauges.get(gauge["id"]) or {"alerted": "normal"})

        if first_run:
            entry = {"alerted": status}
        elif rank > RANK[entry["alerted"]] and rank >= RANK[MIN_LEVEL]:
            events.append({"kind": "rise", "gauge": gauge, "level": status})
            entry = {"alerted": status, "alerted_at": _iso(now)}
        elif rank > RANK[entry["alerted"]]:
            entry["alerted"] = status  # below the alerting level: just track it

        if rank == 0 and RANK[entry["alerted"]] > 0:
            calm = _parse(entry.get("calm_since"))
            if calm is None:
                entry["calm_since"] = _iso(now)
            elif now - calm >= CALM_BEFORE_RESET:
                if RANK[entry["alerted"]] >= RANK["minor"] and not first_run:
                    events.append({"kind": "clear", "gauge": gauge, "level": entry["alerted"]})
                entry = {"alerted": "normal"}
        elif rank > 0:
            entry.pop("calm_since", None)

        gauges[gauge["id"]] = entry
    return events, {"gauges": gauges, "updated": _iso(now)}


# ---------------------------------------------------------------------------
# Writing the alert
# ---------------------------------------------------------------------------

def _gauge_url(gauge: dict) -> str:
    return f"{WIDGET_URL}#gauge-{gauge['id']}"


def _rise_line(event: dict) -> str:
    gauge, level = event["gauge"], event["level"]
    stage = gauge["current"]["gage_height_ft"]
    threshold = gauge["flood_stages"][THRESHOLD_KEY[level]]
    line = (f"{gauge['name']} is at {stage:.2f} ft and has reached {LEVEL_TEXT[level]} "
            f"({threshold:g} ft).")
    crest = gauge.get("nws_forecast") or {}
    if crest.get("peak_stage") is not None:
        when = _parse(crest.get("peak_time"))
        line += f" The National Weather Service forecasts a crest of {crest['peak_stage']:.1f} ft"
        if when:
            local = when.astimezone(CENTRAL)
            line += f" on {local:%A, %b} {local.day}"
        line += "."
    if (gauge.get("current") or {}).get("ice_affected"):
        line += " USGS flags this reading as ice-affected; ice can back water up and raise the level."
    return line


def _clear_line(event: dict) -> str:
    gauge = event["gauge"]
    return (f"{gauge['name']} is back below action stage at "
            f"{gauge['current']['gage_height_ft']:.2f} ft.")


def compose(events: list[dict]) -> dict | None:
    """Subject, plain-text body and HTML body for one email covering every
    event. None when there is nothing to say."""
    rises = sorted((e for e in events if e["kind"] == "rise"), key=lambda e: -RANK[e["level"]])
    clears = [e for e in events if e["kind"] == "clear"]
    if not rises and not clears:
        return None

    if rises:
        top = rises[0]
        flooding = RANK[top["level"]] >= RANK["minor"]
        word = "Flood alert" if flooding else "River watch"
        if len(rises) == 1:
            subject = f"{word}: {top['gauge']['name']} reaches {LEVEL_TEXT[top['level']]}"
        else:
            subject = f"{word}: {len(rises)} central Wisconsin rivers rising"
    elif len(clears) == 1:
        subject = f"All clear: {clears[0]['gauge']['name']} back to normal"
    else:
        subject = f"All clear: {len(clears)} rivers back to normal"

    sections = [(e, _rise_line(e)) for e in rises] + [(e, _clear_line(e)) for e in clears]
    advice = ("Never drive or walk through flood water. For official warnings and forecasts, "
              "see the National Weather Service.") if rises else ""

    text = "\n\n".join(f"{line}\nLive readings: {_gauge_url(e['gauge'])}" for e, line in sections)
    if advice:
        text += f"\n\n{advice}\n{NWS_URL}"
    text += ("\n\n--\nYou asked Wausau Pilot & Review for river alerts. Readings are from USGS and "
             f"NWS gauges and are provisional.\nAll rivers: {WIDGET_URL}")

    items = "".join(
        f'<p style="margin:0 0 16px">{html.escape(line)}<br>'
        f'<a href="{_gauge_url(e["gauge"])}">Live readings for {html.escape(e["gauge"]["short_name"])}</a></p>'
        for e, line in sections)
    advice_html = (
        f'<p style="margin:0 0 16px">Never drive or walk through flood water. For official warnings '
        f'and forecasts, see the <a href="{NWS_URL}">National Weather Service</a>.</p>') if advice else ""
    body_html = (
        '<div style="font-family:Georgia,serif;font-size:16px;line-height:1.5;color:#1c1917;max-width:560px">'
        f'<h1 style="font-size:22px;line-height:1.25;margin:0 0 16px">{html.escape(subject)}</h1>'
        f"{items}{advice_html}"
        '<p style="margin:24px 0 0;font-size:13px;color:#57534e">You asked Wausau Pilot &amp; Review for '
        "river alerts. Readings are from USGS and NWS gauges and are provisional. "
        f'<a href="{WIDGET_URL}">See all rivers</a>.</p></div>')
    return {"subject": subject, "text": text, "html": body_html}


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def _post_json(url: str, body: dict, headers: dict) -> tuple[bool, str]:
    req = Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                  headers={"Content-Type": "application/json", "User-Agent": "wpr-river-alerts", **headers})
    try:
        with urlopen(req, timeout=30) as res:
            return 200 <= res.status < 300, f"HTTP {res.status}"
    except URLError as exc:
        return False, str(getattr(exc, "reason", exc))[:200]


def send_buttondown(message: dict) -> tuple[bool, str]:
    """Send to every subscriber of a Buttondown newsletter. Buttondown owns
    the list, the confirmation email and the unsubscribe link.

    NOT YET RUN AGAINST BUTTONDOWN: the endpoint and the `status` value are
    from its public API reference and need one real send to confirm."""
    key = os.environ.get("BUTTONDOWN_API_KEY", "").strip()
    if not key:
        return False, "BUTTONDOWN_API_KEY not set"
    return _post_json("https://api.buttondown.com/v1/emails",
                      {"subject": message["subject"], "body": message["html"], "status": "about_to_send"},
                      {"Authorization": f"Token {key}"})


SENDERS = {"buttondown": send_buttondown}


def send(message: dict) -> tuple[bool, str]:
    provider = os.environ.get("ALERT_PROVIDER", "").strip().lower()
    if not provider:
        return False, "no provider configured"
    if provider not in SENDERS:
        return False, f"unknown provider {provider!r}"
    return SENDERS[provider](message)


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def _load_state(root: Path) -> dict:
    try:
        return json.loads((root / "alerts" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _append_log(root: Path, row: dict) -> None:
    path = root / "alerts" / "log.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=LOG_FIELDS, lineterminator="\n")
        if new:
            writer.writeheader()
        writer.writerow(row)


def run(payload: dict, root: Path, now: datetime | None = None, dry_run: bool = False,
        sender=send) -> dict | None:
    """One pass. Returns the composed message, or None if nothing crossed.

    State only moves forward when the alert was sent, or when no provider is
    configured at all (watching mode). A provider that fails leaves the state
    alone so the next run tries again.
    """
    now = now or datetime.now(timezone.utc)
    state = _load_state(root)
    events, new_state = decide(payload, state, now)
    message = compose(events)

    sent, detail = False, "dry run"
    if message and not dry_run:
        sent, detail = sender(message)
    retry = bool(message) and not sent and not dry_run and detail != "no provider configured"

    if not dry_run and not retry and new_state.get("gauges") != state.get("gauges"):
        (root / "alerts").mkdir(parents=True, exist_ok=True)
        (root / "alerts" / "state.json").write_text(json.dumps(new_state, indent=1) + "\n", encoding="utf-8")
    if message and not dry_run:
        _append_log(root, {
            "at": _iso(now), "kind": "+".join(sorted({e["kind"] for e in events})),
            "gauges": " ".join(e["gauge"]["id"] for e in events), "subject": message["subject"],
            "sent": "yes" if sent else "no", "detail": detail,
        })
    if message:
        print(f"Alerts: {message['subject']} ({'sent' if sent else 'not sent: ' + detail})")
    else:
        print("Alerts: nothing crossed a threshold")
    return message


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    root = Path(args[0])
    payload_path = Path(args[1]) if len(args) > 1 else (
        Path(__file__).parent.parent / "src" / "data" / "river-data.json")
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    message = run(payload, root, dry_run="--dry-run" in sys.argv)
    if message and "--dry-run" in sys.argv:
        print("\n" + message["text"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

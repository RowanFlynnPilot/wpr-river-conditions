# WPR River & Lake Conditions

River levels, flood status, snowpack and fishing conditions for central Wisconsin, built and maintained by [Wausau Pilot & Review](https://wausaupilotandreview.com).

**Live widget:** https://rowanflynnpilot.github.io/wpr-river-conditions/

It is embedded on the WPR website as an iframe and rebuilt from public data several times a day.

## What it shows

- **A status headline over a river scene drawn from the data.** Water height is the gauge's level against its flood marks, wave speed follows flow, water colour follows flood status, and the sky follows the time of day in Wausau.
- **Seventeen stream gauges** across eight counties (Langlade, Lincoln, Marathon, Oneida, Portage, Shawano, Taylor, Wood), each with level, flow, 24-hour trend, how today compares with normal for the date, and flood thresholds from the National Weather Service.
- **History charts** on every gauge: seven days of two-hour readings, or 90 days and one year of daily values.
- **Flow forecasts, where they have proved accurate.** National Water Model forecasts are scored against what each gauge then read, and shown only on gauges where they hold up.
- **A regional map** with the river network, gauge status, reservoirs, boat launches, radar and a seven-day replay.
- **Snowpack and spring melt:** the water held in the snow in each basin, and what the week's weather is likely to do to it.
- **Reservoir and lake levels** from the Wisconsin Valley Improvement Company and NWS.
- **Fishing conditions:** pressure, wind, sun and moon, feeding windows, in-season lure picks and a daily written summary.
- **Weather alerts and forecast**, upstream rain, and U.S. Drought Monitor status.

## Embed it

```html
<iframe
  src="https://rowanflynnpilot.github.io/wpr-river-conditions/"
  width="100%"
  height="900"
  frameborder="0"
  title="Central Wisconsin River & Lake Conditions"
></iframe>
```

Link straight to one river with `#gauge-<USGS id>`, for example `#gauge-05398000` for the Wisconsin River at Rothschild.

## How it works

```
GitHub Actions ──▶ scripts/fetch_data.py ──▶ river-data.json ──▶ Vite build ──▶ GitHub Pages ──▶ iframe
                          │
                          └──▶ scripts/archive_history.py ──▶ `data` branch (history, forecast scores, alert log)
```

There is no server. A GitHub Action runs the Python scraper, rebuilds the static site and publishes it. The scraper and its helpers use only the Python standard library; the frontend is React and Vite, with Leaflet for the maps.

Long-term history lives as CSV on the repository's `data` branch. The browser reads a gauge's daily history from there when a reader opens a 90-day or one-year chart.

## Data sources

| Source | Used for |
|---|---|
| [USGS Water Data](https://api.waterdata.usgs.gov/) | Gauge readings, daily values, normals for the date |
| [NWS National Water Prediction Service](https://water.noaa.gov/) | Flood thresholds and categories, crest forecasts, National Water Model flow forecasts, lake levels |
| [NWS Alerts](https://api.weather.gov/) | Active weather alerts |
| [NOAA National Snow Analysis](https://www.nohrsc.noaa.gov/nsa/) | Snow depth and snow water equivalent |
| [WVIC](https://wvic.com/) | Reservoir levels, main-stem water temperature |
| [Open-Meteo](https://open-meteo.com/) | Forecast weather, upstream rain |
| [U.S. Drought Monitor](https://droughtmonitor.unl.edu/) | County drought status (NDMC, USDA, NOAA) |
| [U.S. Naval Observatory](https://aa.usno.navy.mil/) | Sun and moon times |
| [RainViewer](https://www.rainviewer.com/) | Radar layer on the map |

None needs a key. All readings are provisional. The widget is a guide, not a substitute for official warnings.

## Local development

Requires Node 20+ and Python 3.10+.

```bash
npm install
python scripts/fetch_data.py     # writes src/data/river-data.json
npm run dev                      # http://localhost:5173/wpr-river-conditions/
npm run build                    # production build to dist/
```

Tests:

```bash
python -m unittest discover -s tests   # scraper, archive and alert engine
npm test                               # frontend utilities
```

## Deployment

Pushing to `main` runs `.github/workflows/deploy.yml`, which fetches data, updates the archive, builds and publishes. The same workflow runs on a schedule. GitHub's scheduler is unreliable, so `infra/dispatch-worker/` holds a small Cloudflare Worker that can trigger it every 30 minutes instead; see its README.

## More detail

[`CLAUDE.md`](CLAUDE.md) is the working reference: every data source and its quirks, the gauge table, the archive layout, the forecast accuracy gate, the alert engine, sponsorship and analytics.

## Contact

Wausau Pilot & Review · 715-301-5539

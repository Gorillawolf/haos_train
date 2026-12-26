# 🚆 Morning Train for Home Assistant

[![Tests](https://github.com/Gorillawolf/haos_train/actions/workflows/tests.yml/badge.svg)](https://github.com/Gorillawolf/haos_train/actions/workflows/tests.yml)

**Is my train on time?** A Home Assistant app that answers that question at a glance for your daily commute, using live data from [Trafikverket](https://data.trafikverket.se)'s open API. It's set up for **Storvreta, Uppsala and Gävle** out of the box, and works with any Swedish stations you configure.

It shows when your train actually leaves, where along the line it is right now, and how punctual it has been. It also creates sensors, so Home Assistant can send a push notification when your train is late or cancelled.

<p align="center">
  <img src="docs/images/morning.png" width="260" alt="Weekday morning: the 07:12 Pågatåg from Höör is 9 minutes late after a signal fault, and the train is between Sösdala and Tjörnarp">
  &nbsp;
  <img src="docs/images/evening.png" width="260" alt="Weekday evening in dark mode: the 17:23 to Hässleholm C is cancelled because of a vehicle fault">
  &nbsp;
  <img src="docs/images/weekend.png" width="260" alt="Saturday: all-day departures toward Malmö, the 13:42 is 4 minutes late and the train is at Tjörnarp">
</p>
<p align="center"><sub>A late morning train · a cancelled evening train (dark mode) · the Saturday all-day view.<br>Screenshots show a <b>simulated</b> commute from Höör to Malmö C and Hässleholm C, to show how the app presents delays. Any station pair works.</sub></p>

**What it does**

- **Your trains.** Set your usual departures and the page, the sensors and the alerts follow them. Mornings and evenings on workdays, all-day departures both ways on weekends and Swedish holidays.
- **Where the train is**, stop by stop, with how late it was at each.
- **Early warning.** Learns from earlier trips, the weather and the train ahead, and often says *Likely ~5 min late* before Trafikverket does. It shows how often it has been right.
- **Other ways to get there** when a train is cancelled or very late: trains and buses sorted by arrival, with when to leave home.
- **Calm phone alerts** for cancellations, delays, track changes and disruptions, through one example automation.
- **Four sensors** for your own automations, a monthly punctuality report, and everything in English or Swedish.

<details><summary>More screenshots</summary>
<p align="center">
  <img src="docs/images/prediction.png" width="260" alt="Early warning: likely 5 minutes late while Trafikverket still says on time">
  <img src="docs/images/bus-instead.png" width="260" alt="Buses around a cancelled train">
  <img src="docs/images/swedish.png" width="260" alt="Swedish view with a track change and a disruption">
  <img src="docs/images/timeline-history.png" width="260" alt="Timeline, departure list and 14-day history">
  <img src="docs/images/accuracy.png" width="260" alt="Prediction accuracy compared with Trafikverket">
  <img src="docs/images/monthly-report.png" width="260" alt="Monthly punctuality report">
</p>
</details>

## Installation

1. Get a free API key at **[data.trafikverket.se](https://data.trafikverket.se)**.
2. In Home Assistant, open **Settings → Apps → App store → ⋮ → Repositories** and add `https://github.com/Gorillawolf/haos_train`.
3. Install **Morning Train**. The first build takes a minute or two.
4. On the **Configuration** tab, paste the key into `api_key` and set `usual_departure`, for example `06:42,07:12`. Save.
5. Switch on **Show in sidebar** and click **Start**.

Every setting, sensor attribute and fix for common problems is in **[the documentation](morning_train/DOCS.md)**, which is also on the app's *Documentation* tab.

## Phone alerts and dashboard card

| Example | What it does |
|---|---|
| [`train_delay_notification.yaml`](examples/train_delay_notification.yaml) | Pushes cancellations, delays, track changes and disruptions for your usual trains |
| [`bike_notification.yaml`](examples/bike_notification.yaml) | Pushes when one of your usual trains doesn't take bikes |
| [`dashboard_card.yaml`](examples/dashboard_card.yaml) | A Markdown card with today's two trips |

For the automations, create a new one, choose **⋮ → Edit in YAML**, paste the file and replace `notify.mobile_app_YOUR_PHONE` with your phone's notify action. For the card, use **Add card → Manual**.

## Privacy

The app only talks to Trafikverket, SMHI, Trafiklab (if you add a key) and your own Home Assistant. What it learns stays in the app's storage. Keys are never logged or shown, and only Home Assistant's login can open the page.

## Development

Only Python's standard library is used. In `morning_train/`:

| File | What's in it |
|---|---|
| `app.py` | The minute-by-minute poll and the web server |
| `trafikverket.py` | Trains, routes, arrivals, traffic messages, track changes |
| `predict.py`, `weather.py` | Early estimates and how right they were; SMHI's forecast |
| `travel.py` | Buses and other ways to get there |
| `alerts.py`, `sensors.py` | What is worth a push; MQTT and REST sensors |
| `history.py`, `common.py` | The history file and reports; settings, texts and calendar |
| `web/index.html` | The page |

The tests use fake APIs, so they run offline without keys:

```
cd morning_train
pip install -r requirements-dev.txt && playwright install chromium
python -m pytest -q tests/
```

To release, raise `version` in `config.yaml`, add an entry to [`CHANGELOG.md`](morning_train/CHANGELOG.md) and push. Home Assistant then offers the update.

---

<sub>Not affiliated with Trafikverket. Train data from Trafikverket's open API at [data.trafikverket.se](https://data.trafikverket.se).</sub>

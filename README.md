# 🚆 Morning Train for Home Assistant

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


### How a delay looks

The screenshots follow one simulated morning. The 07:12 Pågatåg from Kristianstad picks up an 8-minute delay at a signal fault in Hässleholm, before it reaches Höör:

1. **Main card.** The time you actually leave, **07:21**, is shown large in amber. The timetabled **07:12** is struck through next to it, with *Delayed 9 min* and Trafikverket's own note, *Signalfel vid Hässleholm*. Underneath, the app shows what the estimate is based on: the last report (*+9 min at Sösdala, 2 stops away*) and how this train usually ends up from there.
2. **Where is the train?** Stations the train has passed are filled in, each with how late it was there (*+1 min*, *+2 min*, *+8 min*), so you can see where the delay started. The train marker sits *between Sösdala and Tjörnarp*, two stops before Höör. The remaining stops show their new estimated times, so you can see when you'll arrive in Malmö.
3. **Timeline and list.** The 07:12 is the large amber dot. The 07:42 is cancelled and shown in red. The 07:27 Öresundståg to København H is listed too, because it stops in Malmö C on the way.
4. **Cancelled.** In the evening the 17:23 is cancelled. The card turns red and shows *Cancelled* with Trafikverket's reason, *Inställt på grund av fordonsfel*. The list shows that the next train, the 17:53, is running 4 minutes late.
5. **Sensors and notifications.** Meanwhile `sensor.morning_train` reads `delayed` with `delay_minutes: 9`, and the example automation sends **⚠️ 07:12 försenat 9 min**.

It can also warn you **before Trafikverket does**. See [Early delay prediction](#early-delay-prediction).

---

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Early delay prediction](#early-delay-prediction)
- [Installation](#installation)
- [Configuration](#configuration)
- [Sensors](#sensors)
- [Automations and dashboard cards](#automations-and-dashboard-cards)
- [What the page shows](#what-the-page-shows)
- [Weekends and public holidays](#weekends-and-public-holidays)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

---

## Features

| | |
|---|---|
| **On time or late, at a glance** | A big departure time in green, amber or red. When the train is late, the new time is shown with the planned time struck through. |
| **Where is the train?** | A live line diagram of the stations before yours, with a marker on the last station the train reported from. |
| **Your trains, not just the next one** | Set one or more usual departures (for example `06:42,07:12`). The app follows the first one that hasn't left yet. |
| **Two commutes** | Morning toward Uppsala C and evening toward Gävle C, each with its own sensor, timeline and history. |
| **Weekends and holidays** | On Saturdays, Sundays and Swedish public holidays it shows all-day departures in both directions instead. |
| **Early warning** | When the train is late at the stations before yours but Trafikverket still says on time, the app shows *Likely ~5 min late*. It learns from 30 days of history how each train usually develops. |
| **14-day history** | One coloured square per day: green on time, amber late, red cancelled. |
| **Sensors for automations** | `on_time`, `delayed`, `cancelled` or `no_service`, with planned and expected time and minutes of delay. |
| **Light and dark mode** | Follows your device's light or dark setting and works on a phone. |
| **No extra accounts** | Only needs a free Trafikverket API key. Nothing is sent anywhere except Trafikverket and your own Home Assistant. |

---

## How it works

```mermaid
flowchart LR
    TV["Trafikverket open API<br/>TrainAnnouncement + TrainStation"]
    subgraph HA["Home Assistant"]
        APP["Morning Train app<br/>(Python, polls every minute<br/>around your commute)"]
        PAGE["Sidebar page<br/>Morning Train"]
        SENS["sensor.morning_train<br/>sensor.evening_train<br/>sensor.to_uppsala_train<br/>sensor.to_gavle_train"]
        AUTO["Your automations<br/>e.g. push notification"]
        LEARN[("Learned trips<br/>/data/history.json")]
    end
    PHONE["📱 Phone"]

    TV -- "departures, delays,<br/>stops along the route" --> APP
    TV -- "last 30 days<br/>(once a day)" --> LEARN
    LEARN <--> APP
    APP --> PAGE
    APP --> SENS
    SENS --> AUTO --> PHONE
```

1. **Departures.** The app asks Trafikverket for every train leaving Storvreta in your time window. It keeps the trains whose final destination, or one of the stations they pass, is your destination. A Sundsvall train that stops in Gävle counts as a Gävle train.
2. **Delay.** For each train it compares the planned departure with the actual time (if it has left) or the estimated time. A train is *delayed* when that difference reaches `delay_threshold_minutes` (2 by default), and *cancelled* when Trafikverket marks it so.
3. **Your train.** The main card shows your usual departure if you set one, otherwise the next train that hasn't left yet.
4. **Position.** For that train the app fetches every stop on today's journey and finds the last station with a recorded arrival or departure time. That is where the marker goes.
5. **Prediction.** From the delays at the stations before yours, and what similar trips did before, the app estimates how late the train will be when it reaches you. See [Early delay prediction](#early-delay-prediction).
6. **Sensors.** The result is written to Home Assistant as sensors after every update.

**How often it updates.** Every minute from 30 minutes before your window starts until 30 minutes after it ends, and every 10 minutes otherwise. That is a light load on Trafikverket's API.

**Limits to know about.** The position only changes at stations where the train is scheduled to stop, and Trafikverket reports times shortly after the fact, so the marker can lag a minute or two. This is timetable data, not GPS.

---

## Early delay prediction

<img src="docs/images/prediction.png" width="300" align="right" alt="The 07:12 is +3 min at Sösdala two stops away. Trafikverket still says on time, but the app shows Likely ~5 min late, ~07:17, based on 12 days of history">

Trafikverket often updates the delay for your own station late, sometimes only a few minutes before departure. The trains report their actual times at every station along the way, though. The app uses those reports to tell you early.

**What you see** (screenshot on the right, simulated):

- **The main card** says *Likely ~5 min late* and shows **~07:17** when the train is late upstream but Trafikverket still says on time. It explains why: *Last report: +3 min at Sösdala, 2 stops away*, how this train usually ends up from there, and once there is enough history a typical range, *Usually 4–7 min*. It ends with *Trafikverket still says on time*, so you know it's the app's estimate.
- **Where is the train?** shows *+N min* or *on time* at every station passed, and *likely ~07:17* at your station.
- **The departure list and timeline** mark the train amber with *likely +5 min*.
- **The sensor state still follows Trafikverket**, so existing automations behave exactly as before. The estimate is in extra attributes: `likely_late`, `predicted_delay_minutes`, `predicted_expected`, `prediction_basis` and `prediction_method`. See [Sensors](#sensors).

### How it learns

Every finished trip is remembered: the delay at each of the 8 stops before your station, and the delay actually seen at your station. When the app starts, it also **replays the last 30 days from Trafikverket's API** (`history_days`), and after 03:00 each night it fetches the previous day. Each day is only fetched once.

The estimate then uses the first of these that has enough data:

| | Method | What it uses |
|---|---|---|
| 1 | **Same train** | How this train number, which runs the same timetable every day, usually ends up at your station when it looks like this at the station it was last seen at. Needs 4 days. |
| 2 | **Same station** | All learned trips past that station. |
| 3 | **Per stop** | The average extra minutes per stop over all late trips. |
| 4 | **Default** | `delay_growth_per_stop` (0.5 min) for each stop left, until the app has learned more. |

A train that is on time upstream is compared with what on-time trains usually end up as at your station. So a train that tends to lose time late in its route is still flagged.

**Good to know.** Trafikverket doesn't document how far back it keeps history. The app's log shows a line like `backfill: {'days': 21, 'empty': 0, 'trips': 63, 'errors': 0}` with what it found. Set `history_days` to `0` to turn the backfill off. Learned trips stay in the app's private storage in Home Assistant and are never sent anywhere.

<br clear="right"/>

---

## Installation

### 1. Get a Trafikverket API key

Register for free at **[data.trafikverket.se](https://data.trafikverket.se)** and create an API key.

### 2. Add this repository to Home Assistant

1. Go to **Settings → Apps → App store**.
2. Click **⋮** (top right) → **Repositories**.
3. Add `https://github.com/Gorillawolf/haos_train` and close the dialog.
4. Find **Morning Train** in the list and click **Install**. The first build takes a minute or two.

> [!IMPORTANT]
> Home Assistant can only add **public** repositories. If this repository is private, make it public under *Settings → General → Danger Zone* on GitHub first.

### 3. Configure and start

1. Open the **Configuration** tab and paste your key into `api_key`.
2. Optionally set `usual_departure`, for example `06:42,07:12`.
3. Click **Save**, then go to the **Info** tab, switch on **Show in sidebar** and click **Start**.
4. Open **Morning Train** in the sidebar.

---

## Configuration

| Option | Default | What it does |
|---|---|---|
| `api_key` | *(required)* | Your Trafikverket API key. Stored as a password field. |
| `from_station` | `Storvreta` | The station you leave from. |
| `to_station` | `Uppsala C` | Destination of the morning trip, and of the all-day "To Uppsala" view. |
| `window_start` | `06:30` | Start of the morning window. |
| `window_end` | `08:00` | End of the morning window. |
| `usual_departure` | | Your morning train or trains, comma-separated: `07:12` or `06:42,07:12`. |
| `evening_to_station` | `Gävle C` | Destination of the evening trip, and of the all-day "To Gävle" view. |
| `evening_start` | `16:00` | Start of the evening window. |
| `evening_end` | `21:00` | End of the evening window. |
| `evening_usual_departure` | | Your evening train or trains. |
| `dayoff_start` | `00:00` | Start of the all-day window on weekends and holidays. |
| `dayoff_end` | `23:59` | End of the all-day window. |
| `delay_threshold_minutes` | `2` | How many minutes late before a train counts as delayed. `5` matches the railways' own punctuality measure. |
| `delay_growth_per_stop` | `0.5` | Extra minutes a late train is assumed to lose per remaining stop, used until the app has learned enough. |
| `history_days` | `30` | Days of past trips to fetch from Trafikverket when the app starts, to learn from. `0` turns it off. |

Station names must match Trafikverket's names exactly, for example `Uppsala C`, `Gävle C`, `Stockholm C`.

**Several usual departures.** With `06:42,07:12`, the app follows the 06:42 until it has left, then switches to the 07:12. The history shows the worse of the two each day.

---

## Sensors

The app creates four sensors. Only the two that match the kind of day are active; the others read `no_service`.

| Sensor | Active on | Trip |
|---|---|---|
| `sensor.morning_train` | Weekdays | Storvreta → Uppsala C, morning window |
| `sensor.evening_train` | Weekdays | Storvreta → Gävle C, evening window |
| `sensor.to_uppsala_train` | Weekends and holidays | Storvreta → Uppsala C, all day |
| `sensor.to_gavle_train` | Weekends and holidays | Storvreta → Gävle C, all day |

**State:** `on_time`, `delayed`, `cancelled` or `no_service`.

**Attributes:**

| Attribute | Example | Meaning |
|---|---|---|
| `planned` | `07:12` | Timetabled departure from your station |
| `expected` | `07:21` | Actual or estimated departure |
| `delay_minutes` | `9` | Minutes late, according to Trafikverket |
| `destination` | `Uppsala C` | The train's final destination |
| `from`, `to` | `Storvreta`, `Uppsala C` | The trip this sensor follows |
| `usual_departures` | `["06:42", "07:12"]` | Your configured trains |
| `likely_late` | `true` | The app predicts a delay that Trafikverket doesn't show yet |
| `predicted_delay_minutes` | `5` | The app's estimate of the delay at your station |
| `predicted_expected` | `07:17` | The app's estimated departure time |
| `prediction_basis` | `+3 min at Sösdala, 2 stops away` | The report the estimate is based on |
| `prediction_method` | `same_train` | `same_train`, `station`, `per_stop`, `default` or `on_time` |

The prediction attributes are empty once the train has left your station, or before it has reported anywhere.

> [!NOTE]
> The sensors are written by the app, so after a Home Assistant restart they are briefly missing until the app's next update (at most 10 minutes).

---

## Automations and dashboard cards

Ready-to-use examples are in [`examples/`](examples).

### Push notification when your train is late

[`examples/train_delay_notification.yaml`](examples/train_delay_notification.yaml) sends a time-sensitive push to your phone on weekday mornings:

- **⚠️ 07:12 försenat 9 min**, with the expected departure time
- a new message if the delay changes by 2 minutes or more
- **❌ 07:12 är inställt** when cancelled
- **✅ 07:12 går i tid igen** when it recovers
- nothing at all on a normal morning, and nothing after the train has left

To use it: create a new automation, choose **⋮ → Edit in YAML**, paste the file, and replace `notify.mobile_app_YOUR_PHONE` with your phone's notify service (find it under *Developer tools → Actions*). Change `mina_tag` to your own departure times.

### Compact dashboard card

[`examples/dashboard_card.yaml`](examples/dashboard_card.yaml) is a Markdown card that shows both of today's trips on any dashboard. It switches between the weekday and weekend sensors on its own:

```
Storvreta → Uppsala C
07:12 ⚠️ Försenat 9 min
Beräknad avgång 07:21
```

Add it via **Edit dashboard → Add card → Manual** and paste the file.

---

## What the page shows

<img src="docs/images/timeline-history.png" width="300" align="right" alt="Morning timeline, departure list with a cancelled train, and 14-day history">

**Main card.** Your train's departure time, its status, the train type, the track and any disruption note from Trafikverket, such as *Signalfel vid Hässleholm*. Before the train reaches you, it also shows the last report and what the estimate is based on.

**Where is the train?** The stations before yours, with the train marker. Stations already passed are filled in with how late the train was there, your station is ringed and the destination is marked.

**Timeline.** Every departure in your window on one line, coloured by status. Your train is the larger dot.

**All departures.** The same trains as a list with their delay.

**History.** The last 14 days, one square per day. Hover over a square to see the date and delay. History is kept for 60 days.

**Morning / Evening switch.** The page opens on Morning before noon and Evening after.

<br clear="right"/>

---

## Weekends and public holidays

On days off the page shows a banner with the day's name and two tabs, **To Uppsala** and **To Gävle**, each with all departures for the day. The next eight are listed, with *Later today* and *Earlier today* folded away.

The app works out Swedish public holidays itself, Easter included, so no extra integration is needed:

New Year's Day · Epiphany · Good Friday · Easter Sunday · Easter Monday · May Day · Ascension Day · Whit Sunday · National Day · Midsummer Eve · Midsummer Day · All Saints' Day · Christmas Eve · Christmas Day · Boxing Day · New Year's Eve

Christmas Eve, Midsummer Eve and New Year's Eve are included because trains run a Sunday-style timetable on those days.

---

## Troubleshooting

Start with the app's **Log** tab. Trafikverket's error messages are printed there.

| What you see | Likely cause |
|---|---|
| *Can't reach Trafikverket* on the page | Wrong or missing API key, or no internet. The log shows the exact error. |
| *No trains found* | A station name doesn't match Trafikverket's spelling, or no trains run in your window. |
| Sensors missing after a restart | Normal. They come back at the app's next update. |
| The train marker seems stuck | The train is between two stops it doesn't stop at, or Trafikverket hasn't reported the latest station yet. |
| *Likely ~N min late* but no delay later | The estimate is learned from history. It gets better as more days are learned; the method shown under the card tells you how much it knows. |
| Main card shows the wrong train | Set `usual_departure` to your train's exact timetabled time, for example `07:12`. |

---

## Development

```
haos_train/
├── repository.yaml          # makes this a Home Assistant app repository
├── morning_train/
│   ├── config.yaml          # app manifest, options and schema
│   ├── Dockerfile           # python:3.12-alpine, no extra packages
│   ├── app.py               # polling, Trafikverket queries, sensors, web server
│   ├── web/index.html       # the sidebar page (plain HTML, CSS and JS)
│   ├── tests/               # pytest suite with a fake Trafikverket API
│   ├── DOCS.md              # shown on the app's Documentation tab
│   └── CHANGELOG.md
├── examples/                # automation and dashboard card
└── docs/images/             # screenshots for this page
```

The app uses only the Python standard library. It serves the page through Home Assistant ingress on port 8099 and keeps its history and learned trips in `/data/history.json`.

**Running the tests.** The tests use a fake Trafikverket API, so they run offline and never need a key. Playwright is optional; without it the web page tests are skipped.

```
cd morning_train
pip install -r requirements-dev.txt && playwright install chromium
python -m pytest -q tests/
```

**Releasing an update.** Change the code, raise `version` in `morning_train/config.yaml`, add an entry to [`CHANGELOG.md`](morning_train/CHANGELOG.md), then commit and push. Home Assistant offers the update in the App store.

---

<sub>Not affiliated with Trafikverket. Train data from Trafikverket's open API at [data.trafikverket.se](https://data.trafikverket.se).</sub>

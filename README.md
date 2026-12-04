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
- [Buses when a train is cancelled](#buses-when-a-train-is-cancelled)
- [Train ahead, confidence and bikes](#train-ahead-confidence-and-bikes)
- [Weather and leaf fall](#weather-and-leaf-fall)
- [Monthly report](#monthly-report)
- [Disruptions, track changes and Swedish](#disruptions-track-changes-and-swedish)
- [Installation](#installation)
- [Configuration](#configuration)
- [Sensors](#sensors)
- [MQTT entities](#mqtt-entities)
- [Automations and dashboard cards](#automations-and-dashboard-cards)
- [What the page shows](#what-the-page-shows)
- [Weekends and public holidays](#weekends-and-public-holidays)
- [Troubleshooting](#troubleshooting)
- [Security and privacy](#security-and-privacy)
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
| **Train ahead** | When the train before yours is late, history says how often yours is too, and by how much. A warning comes before your train has even started. |
| **Confidence** | Estimates come with a range and a track record: *Likely ~6 min late · usually 4–8 min · right 8 times out of 10*. |
| **No bikes** | Trains where Trafikverket writes *Ingen cykel* are marked, and an example automation pushes to your phone as soon as one of your usual trains doesn't take bikes. |
| **Bus instead** | When your train is cancelled, the buses to the city around that time (before and after), with arrival time, delays and cancellations, from Trafiklab's real-time data. On the weekend tab to the city, the next buses too. |
| **Weather and leaf fall** | SMHI's forecast for your station. The app learns how much snow, leaves on the line, hard frost, strong wind and heavy rain delay your trains, and warns you before the train has even left. |
| **Traffic disruptions** | Trafikverket's traffic messages for your route, such as *Signalfel mellan Hässleholm och Höör*, when they are actually hitting your trains. Other messages on the line are folded away as background info. |
| **Monthly report** | How often each of your usual trains was on time, the average delay and cancellations, month by month. |
| **Track changes** | When your train moves to another track, the main card and the sensor say so. |
| **Prediction accuracy** | Shows how often the early estimate was right, next to Trafikverket's own estimate at the same moment. |
| **Swedish or English** | The whole page, sensor texts and holiday names in Swedish with `language: sv`. |
| **14-day history** | One coloured square per day: green on time, amber late, red cancelled. |
| **Sensors for automations** | `on_time`, `delayed`, `cancelled` or `no_service`, with planned and expected time, delay, track, disruptions, weather, this month's punctuality and the app's estimate. Optionally as real MQTT entities with a device page. |
| **Light and dark mode** | Follows your device's light or dark setting and works on a phone. |
| **No extra accounts** | Only needs a free Trafikverket API key (bus times need a free Trafiklab key too). The app only talks to Trafikverket, SMHI (for the weather at your station, no key needed), Trafiklab (if you add a key) and your own Home Assistant. |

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
| 0 | **Same weather** | When today has snow, leaves on the line or another condition below: trips past that station in the same conditions. Needs 4 such trips. |
| 1 | **Same train** | How this train number, which runs the same timetable every day, usually ends up at your station when it looks like this at the station it was last seen at. Needs 4 days. |
| 2 | **Same station** | All learned trips past that station. |
| 3 | **Per stop** | The average extra minutes per stop over all late trips. |
| 4 | **Default** | `delay_growth_per_stop` (0.5 min) for each stop left, until the app has learned more. |

A train that is on time upstream is compared with what on-time trains usually end up as at your station. So a train that tends to lose time late in its route is still flagged.

**How accurate is it?** For every trip, the app remembers its last estimate made while the train was still 2 or more stops away, and what Trafikverket said at that same moment. When the train leaves, both are compared with the real departure. The **Prediction accuracy** card shows how often each was within ±2 minutes over the last 30 days.

<img src="docs/images/accuracy.png" width="300" alt="Prediction accuracy card: this app 83%, Trafikverket at the same time 52%, over 23 trips">

**Good to know.** Trafikverket only seems to keep about 5 days of history. The app's log shows a line like `backfill: {'days': 10, 'empty': 50, 'trips': 110, 'errors': 0}` with what it found. Everything the app learns is kept in its own storage, up to `learned_trips_max` trips per trip type (1000 by default, several months of mornings), so the history grows beyond what Trafikverket keeps. Set `history_days` to `0` to turn the backfill off. Learned trips stay in the app's private storage in Home Assistant and are never sent anywhere.

<br clear="right"/>

---

## Train ahead, confidence and bikes

**The train ahead.** On single track a late train often makes the one behind it late too. The app looks at the train that leaves your station before yours (up to an hour before, also before your time window) and, from the day-by-day history it already keeps, at what happened to your train on days when that one was about as late. When the train ahead is late now and your train was usually late too in that situation (4 such days are enough), the card turns amber before your train has even started: *The 06:50 train ahead is +8 min. When it is, this train usually ends up +6 min (late 7 of 9 times).* With fewer days it says how many it has seen so far. The sensor has `train_ahead` and `prediction_method: knock_on`. Days saved before 1.9.0 are used too, so it works from the start.

**Confidence.** Every early estimate is checked against what happened (within 2 minutes counts as right). The card shows the spread and the track record under *Likely ~6 min late*: *usually 4–8 min · right 8 times out of 10*. The track record is for that kind of estimate (train ahead, weather, the train's position…) when there are 5 or more in the last 30 days, otherwise for all of them. Sensor attributes: `prediction_range`, `prediction_confidence` (the text) and `prediction_confidence_percent`. The example notification adds it in brackets.

**Bikes.** Trafikverket writes notes like *Ingen cykel* or *Inga cyklar* on trains with no room for bikes. The app marks those trains with a red 🚲 tag on the card and in the list, and the sensor gets `no_bike`, `bike_note` and `no_bike_usual`: your usual trains today that don't take bikes and haven't left (or the shown train, without usual departures). [`examples/bike_notification.yaml`](examples/bike_notification.yaml) pushes *🚲 Ingen cykel på 07:12* to your phone the moment a new one appears, for both the morning and the evening. It doesn't repeat itself on refreshes or after a restart.

---

## Buses when a train is cancelled

<img src="docs/images/bus-instead.png" width="300" align="right" alt="Cancelled 07:12 train with a green Bus instead card: four buses to Malmö C with arrival times, one late and one cancelled">

When your train is cancelled, a green *Bus instead* card appears under it with the buses around that time, both before and after (`bus_window_minutes`, 30 by default):

- **Morning:** buses from your station to the city.
- **Evening:** buses from the city home to your station.
- **Weekend tab to the city:** the next buses for the coming hour, next to the trains.

Each row shows the departure (with Trafiklab's real-time delay), the line, when it arrives and which stop letter it leaves from. Cancelled buses are struck through and buses that have already left are dimmed. If you have usual departures, the card stays up for 30 minutes after a cancelled usual train even when the main card has moved on to the next train. Cancelled trains you don't usually take don't show buses.

**Which buses?** Bus numbers can't be trusted for the direction: a bus that arrives from the city as one line often turns around and goes back as another. So the app doesn't go by the number or the sign. For every bus it reads the trip's actual list of stops and keeps only the ones that reach the city (or your stop, in the evening) after leaving. That list also gives the arrival time. Use `bus_lines` (for example `110,115`) to show only certain lines.

**Setting it up:**

1. Create a free account at [trafiklab.se](https://www.trafiklab.se/), make a project and add a key for **Trafiklab Realtime APIs**.
2. Put it in `trafiklab_key`. Bus stops are looked up by name: `bus_stop` defaults to your station and `bus_city_stop` to the city's *Centralstation*. The log shows which stop was found, e.g. `Trafiklab: bus stop 'Storvreta' is Storvreta (740…)`.

**Calls.** Bus times are close to live: departures are refreshed every minute (Trafiklab itself updates every 60 seconds) and each bus's stops and arrival time every 2 minutes during a cancellation, every 3 on the weekend tab. At night (00:30–05:00) the weekend tab only asks every 15 minutes. The app only asks Trafiklab when a train is cancelled or the weekend tab to the city is active. A whole weekend day uses about 1,800 calls and a cancelled morning about 350, so a normal month stays around 20,000. Like Trafiklab, the app counts calls over the last 30 days. It never goes over `trafiklab_calls_per_30_days` (80,000 by default), and it slows down past half of it (twice as slow) and past 80 % (four times as slow) so the budget lasts.

The sensor gets the buses as `buses`, and the first one that hasn't left as `next_bus` (`07:00 (115)`) and `next_bus_arrives`. The example notification adds it to the *cancelled* message: *Buss 07:00 (115), framme 07:25.*

<br clear="right"/>

---

## Weather and leaf fall

The app fetches [SMHI's open point forecast](https://opendata.smhi.se/) for your station every 30 minutes (no key needed) and looks for the conditions that are known to slow trains down:

| Condition | When |
|---|---|
| ❄️ **Snow** | Snow or sleet in the forecast, or rain at 0.5 °C or colder |
| 🍂 **Leaves on the line** | Trafikverket's leaf-slip season, weeks 36–46, when the rails are damp (rain or humidity 90 %+) or the wind (gusts 10 m/s+) brings leaves down |
| 🥶 **Hard frost** | −10 °C or colder |
| 💨 **Strong wind** | Gusts of 15 m/s or more |
| 🌧️ **Heavy rain** | 2 mm per hour or more |

There is no live data source for falling leaves in Sweden, so the app uses Trafikverket's own leaf-slip season together with SMHI's weather.

**How it learns.** The app keeps an hourly log of these conditions at your station, and every learned trip is tagged with the weather when it ran. Once there are 4 trips in a condition and 4 in calm weather, it knows how much later your trains usually are in that weather.

**What you see.** The main card shows the conditions for your departure, for example *❄️ Snow · Weather at 07:00: −3° · 4 m/s*, and what the app has learned: *In snow your trains are usually 6 min later than in calm weather (5 trips)*, or *Learning how snow affects your trains: 2 of 4 trips so far*.

**Early warning.** Before your train has even started, if the weather says it will probably be late, the card turns amber with *Likely ~7 min late* and *Weather warning: in snow this train usually ends up +7 min (5 trips)*. The sensor sets `likely_late` with `prediction_method: outlook`, so the example notification fires. Once the train is under way, the live estimate takes over and uses trips in the same weather first.

**Good to know.** The weather log starts when you install 1.7.0, and trips learned before that have no weather, so it takes some snowy days before snow is learned. Leaf fall is learned next autumn. Turn the weather off with `weather: false`.

---

## Monthly report

<img src="docs/images/monthly-report.png" width="300" align="right" alt="Monthly report card: November 2026, 85% on time, then 06:42 80% and 07:12 90%">

At the bottom of the page, a card shows how your usual departures did per month: the share on time (less than `delay_threshold_minutes` late and not cancelled), the average delay and how many were cancelled, together and one train at a time. Tap a month to switch. Without usual departures it covers all trains in the window. Today is left out until the day is over.

Days older than 60 are kept as monthly totals, so the report goes back up to six months on the page and three years in storage. The sensor has the current month as `punctuality_percent`, `punctuality_avg_delay`, `punctuality_cancelled`, `punctuality_trips` and `punctuality_month`.

<br clear="right"/>

---

## Disruptions, track changes and Swedish

<img src="docs/images/swedish.png" width="300" align="right" alt="Swedish view: Försenat 9 min, Spårändrat: spår 4 (var 2), and a Trafikstörning card about a signal fault between Hässleholm and Höör">

**Traffic disruptions.** The app reads Trafikverket's ongoing rail events (`OperativeEvent`, which replaced the old `TrainMessage` in 2025) for the counties your route runs through, and keeps the ones that affect a station on it. Events that Trafikverket still lists as ongoing more than 30 minutes after their expected end, with no update since, are left out.

Trafikverket often marks a whole line as affected, so an event far away can list your station too. An event therefore only counts as a disruption when it is active during the rest of today's travel window **and** your trains are actually hit: late, likely late or cancelled. Then it appears in a red card under the main card, with Trafikverket's description and when it is expected to clear, and the sensor gets it as `disruption` (the latest header) and `disruptions` (up to three). Other events on the line are folded into a grey *Traffic info on the line* row and the `nearby_disruptions` attribute, and never trigger the notification. Turn all of this off with `disruptions: false`.

**Track changes.** The app remembers the first track announced for each train. If it changes, or Trafikverket marks the departure as *Spårändrat*, the main card shows the new track highlighted with the old one next to it, and the sensor sets `track_changed`, `track` and `previous_track`.

**Swedish.** Set `language: sv` and the page, the position texts (*Mellan Sösdala och Tjörnarp*), the estimate's basis (*+3 min vid Tierp, 4 stationer bort*), tab names and holiday names (*Julafton*) are in Swedish. The screenshot shows the simulated route in Swedish.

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
| `learned_trips_max` | `1000` | Learned trips kept per trip type (50 to 20000). Older ones are dropped first. |
| `language` | `en` | `en` or `sv`. |
| `disruptions` | `true` | Show Trafikverket's traffic messages for your route. |
| `weather` | `true` | Use SMHI's forecast for your station to learn and warn about weather delays. |
| `trafiklab_key` | | Free key for Trafiklab Realtime APIs. Turns on bus times. |
| `bus_lines` | *(all)* | Only these bus lines, e.g. `110,115`. |
| `bus_stop` | *(your station)* | Your bus stop's name as Trafiklab knows it. |
| `bus_city_stop` | *(city Centralstation)* | The city stop, e.g. `Uppsala Centralstation`. |
| `bus_window_minutes` | `30` | How far before and after a cancelled train to look for buses (5–90). |
| `trafiklab_calls_per_30_days` | `80000` | The most Trafiklab calls in any 30 days. Keep it under your key's limit (shown on trafiklab.se). |
| `mqtt` | `false` | Publish the sensors as MQTT entities. See [MQTT entities](#mqtt-entities). |
| `mqtt_host`, `mqtt_port`, `mqtt_username`, `mqtt_password` | | Only for a broker that isn't Home Assistant's own Mosquitto app. Leave empty otherwise. |

Station names must match Trafikverket's names exactly, for example `Uppsala C`, `Gävle C`, `Stockholm C`.

**Several usual departures.** With `06:42,07:12`, the app follows the 06:42 until it has left, then switches to the 07:12. The history shows the worse of the two each day.

---

## Sensors

The app creates four sensors. Only the two that match the kind of day are active; the others are *unavailable* (until 1.7.0 they read `no_service`).

| Sensor | Active on | Trip |
|---|---|---|
| `sensor.morning_train` | Weekdays | Storvreta → Uppsala C, morning window |
| `sensor.evening_train` | Weekdays | Storvreta → Gävle C, evening window |
| `sensor.to_uppsala_train` | Weekends and holidays | Storvreta → Uppsala C, all day |
| `sensor.to_gavle_train` | Weekends and holidays | Storvreta → Gävle C, all day |

**State:** `on_time`, `delayed`, `cancelled`, or `no_service` when no train runs in the window. *Unavailable* on days the trip doesn't run.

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
| `prediction_basis` | `+3 min at Sösdala, 2 stops away` | The report the estimate is based on, or `Snow: trains here usually end up +7 min (5 trips)` |
| `prediction_method` | `same_train` | `weather`, `same_train`, `station`, `per_stop`, `default`, `on_time`, `outlook` (a weather warning before the train has started) or `knock_on` (the train ahead is late) |
| `prediction_range` | `4–8` | Usual spread of the estimate, minutes |
| `prediction_confidence`, `prediction_confidence_percent` | `usually 4–8 min, right 8 times out of 10`, `80` | How often this kind of estimate was right (within 2 min) in the last 30 days |
| `train_ahead` | `{planned: "06:50", delay: 8}` | The train before yours from your station |
| `no_bike`, `bike_note` | `true`, `Ingen cykel` | The shown train doesn't take bikes, and Trafikverket's text |
| `no_bike_usual` | `["07:12"]` | Your usual trains today that don't take bikes and haven't left |
| `prediction_accuracy` | `83` | % of early estimates within ±2 min over 30 days (empty until measured) |
| `prediction_accuracy_trips` | `23` | How many trips that is based on |
| `track` | `4` | Departure track |
| `track_changed` | `true` | The track changed since it was first announced |
| `previous_track` | `2` | The track before the change |
| `disruption` | `Signalfel` | Header of the latest traffic message on your route, or empty |
| `disruptions` | `[{header, description, start, expected_end, updated}]` | Up to three traffic messages that are hitting your trains |
| `nearby_disruptions` | `["Gävle-Arlanda-Stockholm"]` | Other messages on the line that aren't hitting your trains |
| `weather` | `{time, temp, wind, gust, precip}` | SMHI's forecast for your departure |
| `weather_conditions` | `["snow"]` | `snow`, `leaves`, `cold`, `wind`, `rain` |
| `weather_extra_minutes` | `6` | How much later your trains usually are in that weather (empty while learning) |
| `punctuality_percent` | `85` | % on time this month (finished days) |
| `punctuality_avg_delay` | `0.9` | Average delay this month, minutes |
| `punctuality_cancelled`, `punctuality_trips` | `1`, `40` | Cancellations and trips this month |
| `punctuality_month` | `November 2026` | The month the numbers are for |
| `buses` | `[{line, planned, expected, arrives, cancelled}]` | Buses around a cancelled train, or the next buses on the weekend tab to the city |
| `next_bus`, `next_bus_arrives` | `07:00 (115)`, `07:25` | The first of them that hasn't left |

The prediction attributes are empty once the train has left your station, or before it has reported anywhere.

> [!NOTE]
> The sensors are written by the app, so after a Home Assistant restart they are briefly missing until the app's next update (at most 10 minutes).

---

## MQTT entities

By default the app writes its sensors straight into Home Assistant. That works, but those sensors disappear for a few minutes after a restart, can't be renamed or put in an area, and have no device page.

With `mqtt: true` the app publishes them over MQTT instead, as a **Morning Train** device with four entities. They keep the same entity IDs (`sensor.morning_train` and so on), so dashboards and automations keep working. MQTT keeps the last value, so they're there right after a restart, and they turn *unavailable* if the app stops updating for 30 minutes, and on days their trip doesn't run.

**Setup.** If you use the Mosquitto app (for example for Zigbee2MQTT), just set `mqtt: true` and restart Morning Train. The app gets the broker address and login from Home Assistant. For another broker, also fill in `mqtt_host`, `mqtt_port`, `mqtt_username` and `mqtt_password`.

When it switches over, the app removes its old sensors first, so the MQTT entities can take the same IDs. If you still end up with `sensor.morning_train_2`, delete the old entity under *Settings → Entities* and rename the new one. If the broker can't be reached, the app falls back to the old way until MQTT works, and logs why.

---

## Automations and dashboard cards

Ready-to-use examples are in [`examples/`](examples).

### Push notification when your train is late

[`examples/train_delay_notification.yaml`](examples/train_delay_notification.yaml) sends a time-sensitive push to your phone on weekday mornings:

- **🔮 07:12 troligen ~5 min sen**: the early warning, while Trafikverket still says on time, with the basis (*+3 min vid Sösdala, 2 stationer bort*)
- **⚠️ 07:12 försenat 9 min**, with the expected departure time, and again if the delay changes by 2 minutes or more
- **❌ 07:12 är inställt** when cancelled
- **✅ 07:12 går i tid igen** when it recovers
- **🔀 07:12 går från spår 4** with the old track, when the track changes
- **🚧 Trafikstörning: Signalfel** with Trafikverket's description, when a new traffic message affects your route
- nothing at all on a normal morning, and nothing after the train has left

Delay messages replace each other on the phone, so you see the latest, while track and disruption messages stay separate.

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

**Weather.** Under the main card's details: today's conditions for your departure and what the app has learned about them. See [Weather and leaf fall](#weather-and-leaf-fall).

**Traffic disruption.** A red card with Trafikverket's messages that are hitting your trains. Other messages on the line are in a grey row you can unfold.

**Prediction accuracy.** How often the early estimate and Trafikverket's own estimate were within ±2 minutes.

**Monthly report.** Share of your trains on time per month. See [Monthly report](#monthly-report).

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
| `sensor.morning_train_2` after turning on MQTT | The old sensor still held the ID. Delete it under *Settings → Entities* and rename the new one. |
| Log says `MQTT publish failed` | The broker isn't reachable or refused the login. Check that the Mosquitto app runs, or the `mqtt_` options. The sensors keep working the old way meanwhile. |
| Bus card says *Trafiklab didn't accept the key* | Check `trafiklab_key`. It must be a key for **Trafiklab Realtime APIs**, and a new key can take a few minutes to start working. |
| Bus card says *no bus stop called …* | Set `bus_stop` / `bus_city_stop` to the name Trafiklab uses, as on UL's site or in the UL app. |
| No buses although the train is cancelled | Buses only show for your usual departures (when you have set them) and within `bus_window_minutes`. Check `bus_lines`. |
| Log says `SMHI weather failed` | SMHI couldn't be reached. The app retries every 5 minutes and works without weather meanwhile. `SMHI weather: N forecast hours for …` means it works. |
| A traffic message is in the grey row, not the red card | Your trains aren't late or cancelled right now, so it isn't hitting you. It moves to the red card if they are. |
| Log says `history: … was damaged and is kept as …` | The history file couldn't be read (for example after a crash). The app keeps the old file and starts a new history. |
| The page says *403 Forbidden* | It was opened directly on port 8099. Open it from the sidebar instead, which goes through Home Assistant's login. |
| Main card shows the wrong train | Set `usual_departure` to your train's exact timetabled time, for example `07:12`. |

---

## Security and privacy

- **Only Home Assistant can open the page.** The app's web server answers only Home Assistant's ingress proxy, which checks your login first. Other apps on the same internal network get *403 Forbidden*. The page sends strict security headers (a Content Security Policy that blocks loading or sending anything to other sites, `nosniff`, no referrer).
- **Secrets stay put.** The API keys and MQTT password are password fields in the configuration, are only sent to Trafikverket and your broker, never appear in the log, the page or the sensors.
- **External text is handled as text.** Station names, train data and traffic messages from Trafikverket are escaped on the page and in the queries sent to Trafikverket, so odd characters can't change either.
- **Damaged data can't take the page down.** Unexpected data from Trafikverket or SMHI is skipped train by train, the history file is written safely (a power cut can't leave it half-written) and checked when it's read. If it's ever damaged it is kept aside as `history.json.broken-…` and a new one is started.
- **Options are checked.** Times must look like `06:30`, usual departures like `06:42,07:12`, and numbers are limited to sensible ranges, so a typo is caught when you save instead of when the app runs.
- **Nothing to install.** The app uses only Python's standard library, so there are no third-party packages to trust or update.
- **Your data stays at home.** Learned trips and history are kept in the app's own storage in Home Assistant. The app only talks to Trafikverket, SMHI, Trafiklab (only with a key) and your own Home Assistant.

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
│   ├── tests/               # 77 tests with a fake Trafikverket API and a fake MQTT broker
│   ├── DOCS.md              # shown on the app's Documentation tab
│   └── CHANGELOG.md
├── .github/workflows/       # runs the tests on GitHub on every push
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

GitHub runs the same tests on every push, and the badge at the top shows the result.

**Releasing an update.** Change the code, raise `version` in `morning_train/config.yaml`, add an entry to [`CHANGELOG.md`](morning_train/CHANGELOG.md), then commit and push. Home Assistant offers the update in the App store.

---

<sub>Not affiliated with Trafikverket. Train data from Trafikverket's open API at [data.trafikverket.se](https://data.trafikverket.se).</sub>

# Morning Train

Shows whether your train from Storvreta is on time, using live data from Trafikverket.

## Setup

1. Get a free API key at <https://data.trafikverket.se>.
2. Paste it into `api_key` on the **Configuration** tab and start the app.
3. Open **Morning Train** in the sidebar.

## Options

| Option | Default | Meaning |
|---|---|---|
| `api_key` | | Your Trafikverket API key (required) |
| `from_station` | Storvreta | Station you leave from |
| `to_station` | Uppsala C | Morning destination |
| `window_start` / `window_end` | 06:30 / 08:00 | Morning time window |
| `usual_departure` | | Your train(s), e.g. `06:42,07:12`. The app follows the first that hasn't left yet. The time doesn't have to be exact: the nearest train within 4 minutes, earlier or later, counts |
| `evening_to_station` | Gävle C | Evening destination |
| `evening_start` / `evening_end` | 16:00 / 21:00 | Evening time window |
| `evening_usual_departure` | | Your evening train(s) |
| `dayoff_start` / `dayoff_end` | 00:00 / 23:59 | Window on weekends and public holidays |
| `delay_threshold_minutes` | 2 | Minutes late before a train counts as delayed |
| `alert_step_minutes` | 5 | How much worse a delay must get before it is pushed again |
| `delay_growth_per_stop` | 0.5 | Extra minutes a late train is assumed to lose per remaining stop, until enough history is learned |
| `history_days` | 30 | Days of past trips to fetch from Trafikverket at start-up, to learn from. `0` turns it off |
| `learned_trips_max` | 1000 | Learned trips kept per trip type |
| `language` | en | `en` or `sv` |
| `disruptions` | true | Show Trafikverket's traffic messages for your route |
| `weather` | true | Use SMHI's forecast to learn and warn about weather delays (snow, leaves on the line, frost, wind, rain) |
| `trafiklab_key` | | Free key for Trafiklab Realtime APIs (trafiklab.se); turns on bus times |
| `bus_lines` | (all) | Only these bus lines, e.g. `110,115` |
| `bus_stop` | (your station) | Your bus stop, as Trafiklab names it |
| `bus_city_stop` | (city Centralstation) | The city bus stop, e.g. `Uppsala Centralstation` |
| `bus_window_minutes` | 30 | How far before and after a cancelled train to look for buses |
| `walk_to_station_minutes` / `walk_to_bus_minutes` | 0 | Your walk, used for *when to leave* |
| `trafiklab_calls_per_30_days` | 80000 | The most Trafiklab calls in any 30 days; keep it under your key's limit |
| `mqtt` | false | Publish the sensors as MQTT entities (see below) |
| `mqtt_host` … `mqtt_password` | | Only for a broker other than the Mosquitto app |

Station names must match Trafikverket's names exactly (for example `Uppsala C`, `Gävle C`).

## Sensors

| Sensor | When it updates |
|---|---|
| `sensor.morning_train` | Weekdays, morning window |
| `sensor.evening_train` | Weekdays, evening window |
| `sensor.to_uppsala_train` | Weekends and public holidays |
| `sensor.to_gavle_train` | Weekends and public holidays |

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
| `push_accuracy`, `pushes_scored` | `80`, `10` | % of "likely late" pushes that were right, and how many were scored |
| `alert_id`, `alert_kind`, `alert_title`, `alert_message`, `alert_train` | `2026-11-27:morning:1`, `delayed`, … | The latest push. They change only when a new one is due |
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

## Early delay prediction

Trafikverket often updates the delay for your station late. The app looks at the actual times at the stations before yours and estimates the delay early. The main card then says *Likely ~N min late*, with the report it is based on, and "Where is the train?" shows how late the train was at each station it has passed.

The estimate learns from every finished trip, and from the last `history_days` days fetched from Trafikverket at start-up (then once a day after 03:00). It prefers, in order: how this same train usually develops from where it was last seen (4+ days of history), all trips past that station, the average growth per stop, and finally `delay_growth_per_stop`. The log line `backfill: {...}` shows how much history was found.

The sensor state still follows Trafikverket, so existing automations keep working. Learned trips are stored in the app's private storage and never leave Home Assistant.

## Disruptions, track changes and accuracy

**Disruptions.** Trafikverket's traffic messages for your route are shown in a red card, and in the sensor as `disruption` and `disruptions`, when they are active during the rest of your travel window and your trains are late, likely late or cancelled. Other messages on the line are folded into a grey row and `nearby_disruptions`.

**Weather and leaf fall.** Every 30 minutes the app gets SMHI's forecast for your station and logs snow, leaves on the line (Trafikverket's leaf-slip season, weeks 36–46, with damp rails or wind), hard frost, strong wind and heavy rain. Each learned trip is tagged with its weather. With 4 trips in a condition and 4 in calm weather, the card says how much later your trains usually are, the live estimate uses trips in the same weather first, and before the train has started the app can warn *Likely ~N min late* (`prediction_method: outlook`).

**Train ahead.** When the train before yours (up to an hour earlier) is late, the app looks at what happened to your train on earlier days when that one was about as late, and warns *Likely ~N min late* before your train starts (`prediction_method: knock_on`, attribute `train_ahead`).

**Confidence.** Estimates show their spread and how often that kind of estimate was right in the last 30 days: *usually 4–8 min · right 8 times out of 10* (`prediction_range`, `prediction_confidence`, `prediction_confidence_percent`).

**Bikes.** Trains marked *Ingen cykel* by Trafikverket get a 🚲 tag; `no_bike_usual` lists your usual trains today without bike room, for the example `bike_notification.yaml` automation that pushes to your phone.

**Other ways to get there.** When your train is cancelled or very late, a card lists trains and buses by arrival time, with when to leave home. On a normal day it opens when you tap it.

**Buses when a train is cancelled.** Create a free project at [trafiklab.se](https://www.trafiklab.se/) with a key for *Trafiklab Realtime APIs* and put it in `trafiklab_key`. Then a cancelled train gets a card with the buses around that time: from your stop to the city in the morning, from the city home in the evening, and the next buses on the weekend tab to the city. Each bus's real list of stops decides whether it goes the right way (line numbers change when buses turn around), and gives the arrival time. Sensor attributes: `buses`, `next_bus`, `next_bus_arrives`. Bus times refresh every minute; the app counts Trafiklab calls over the last 30 days and never goes over `trafiklab_calls_per_30_days`.

**Monthly report.** On time share, average delay and cancellations per month, for each usual departure and together. Days older than 60 are kept as monthly totals.

**Track changes.** If your train's track changes after it was first announced, the main card highlights the new track and the sensor sets `track_changed`.

**Accuracy.** The *Prediction accuracy* card compares each trip's first estimate, and Trafikverket's estimate at the same moment, with the real departure over the last 30 days, split by distance (before the train started, 5+, 3–4 and 2 stops away). It also shows how often a "likely late" push was right.

**Pushes.** The app decides when something is worth a notification and changes `alert_id` only then: cancellations, track changes and new disruptions at once (once each); "late" when it reaches your threshold and then only when it is `alert_step_minutes` (5) worse than the last push; an estimate must hold for two polls in a row; at most one delay push per 5 minutes; "on time again" once. Use `examples/train_delay_notification.yaml`, which simply sends `alert_title` and `alert_message` when `alert_id` changes.

## MQTT entities

With `mqtt: true` the sensors are published over MQTT as a *Morning Train* device, with the same entity IDs. They survive restarts and can be renamed and put in areas. With the Mosquitto app nothing else is needed; the app gets the broker from Home Assistant. If you end up with `sensor.morning_train_2`, delete the old entity under *Settings → Entities* and rename the new one. If the broker can't be reached, the app keeps writing the sensors the old way and logs `MQTT publish failed`.

## Weekends and public holidays

On Saturdays, Sundays and Swedish public holidays (Christmas Eve, Midsummer Eve and New Year's Eve included) the app shows all-day departures in both directions instead of the commute windows.

## Security

The page only answers Home Assistant's ingress (open it from the sidebar), with strict security headers. The API key and MQTT password are never logged or shown. Unexpected data from Trafikverket or SMHI is skipped instead of breaking the app, and a damaged history file is kept aside as `history.json.broken-…`.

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
| Main card shows the wrong train | Set `usual_departure` to your train's timetabled time, for example `07:12`. The page says so if no train matches. |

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
| `usual_departure` | | Your train(s), e.g. `06:42,07:12`. The app follows the first that hasn't left yet |
| `evening_to_station` | Gävle C | Evening destination |
| `evening_start` / `evening_end` | 16:00 / 21:00 | Evening time window |
| `evening_usual_departure` | | Your evening train(s) |
| `dayoff_start` / `dayoff_end` | 00:00 / 23:59 | Window on weekends and public holidays |
| `delay_threshold_minutes` | 2 | Minutes late before a train counts as delayed |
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

State is `on_time`, `delayed`, `cancelled` or `no_service`, as reported by Trafikverket. Sensors for trips that don't run today (weekday trips at weekends and the other way round) are *unavailable*. Attributes: `planned`, `expected`, `delay_minutes`, `destination`, `from`, `to`, `usual_departures`, the app's own estimate: `likely_late`, `predicted_delay_minutes`, `predicted_expected`, `prediction_basis`, `prediction_method`, `prediction_accuracy`, `prediction_accuracy_trips`, `push_accuracy`, `pushes_scored`, the push to send: `alert_id`, `alert_kind`, `alert_title`, `alert_message`, `alert_train` (they change only when a push is due, see below), and `track`, `track_changed`, `previous_track`, `disruption`, `disruptions`, `nearby_disruptions`, `weather`, `weather_conditions`, `weather_extra_minutes`, and this month's `punctuality_percent`, `punctuality_avg_delay`, `punctuality_cancelled`, `punctuality_trips`, `punctuality_month`.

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

**Buses when a train is cancelled.** With a `trafiklab_key`, a cancelled train gets a card with the buses around that time: from your stop to the city in the morning, from the city home in the evening, and the next buses on the weekend tab to the city. Each bus's real list of stops decides whether it goes the right way (line numbers change when buses turn around), and gives the arrival time. Sensor attributes: `buses`, `next_bus`, `next_bus_arrives`. Bus times refresh every minute; the app counts Trafiklab calls over the last 30 days and never goes over `trafiklab_calls_per_30_days`.

**Monthly report.** On time share, average delay and cancellations per month, for each usual departure and together. Days older than 60 are kept as monthly totals.

**Track changes.** If your train's track changes after it was first announced, the main card highlights the new track and the sensor sets `track_changed`.

**Accuracy.** The *Prediction accuracy* card compares each trip's first estimate, and Trafikverket's estimate at the same moment, with the real departure over the last 30 days, split by distance (before the train started, 5+, 3–4 and 2 stops away). It also shows how often a "likely late" push was right.

**Pushes.** The app decides when something is worth a notification and changes `alert_id` only then: cancellations, track changes and new disruptions at once (once each); "late" when it reaches your threshold and then only when it is `alert_step_minutes` (5) worse than the last push; an estimate must hold for two polls in a row; at most one delay push per 5 minutes; "on time again" once. Use `examples/train_delay_notification.yaml`, which simply sends `alert_title` and `alert_message` when `alert_id` changes.

## MQTT entities

With `mqtt: true` the sensors are published over MQTT as a *Morning Train* device, with the same entity IDs. They survive restarts and can be renamed and put in areas. With the Mosquitto app nothing else is needed; the app gets the broker from Home Assistant. If the broker can't be reached, the app keeps writing the sensors the old way and logs `MQTT publish failed`.

## Weekends and public holidays

On Saturdays, Sundays and Swedish public holidays (Christmas Eve, Midsummer Eve and New Year's Eve included) the app shows all-day departures in both directions instead of the commute windows.

## Security

The page only answers Home Assistant's ingress (open it from the sidebar), with strict security headers. The API key and MQTT password are never logged or shown. Unexpected data from Trafikverket or SMHI is skipped instead of breaking the app, and a damaged history file is kept aside as `history.json.broken-…`.

## Troubleshooting

Open the **Log** tab. A wrong API key or station name shows up there as an error from Trafikverket.

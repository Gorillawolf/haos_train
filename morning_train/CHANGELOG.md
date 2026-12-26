# Changelog

## 1.10.2
- Usual departures match the nearest train within **4 minutes**, earlier or later (3 in 1.10.1), so the times don't have to be exact.
- Housekeeping: `app.py` is split into nine smaller files and repeated code is gone. Nothing else changes on the page, in the sensors or in the alerts, except that *Other ways to get there* now explains a refused Trafiklab key instead of saying *HTTPError*.
- The README is a short introduction; settings, attributes and troubleshooting are in the documentation tab.

## 1.10.1
- **Usual departures survive small timetable changes.** A usual departure now matches the nearest train within 3 minutes (07:39 follows the 07:38). Before, a train that had moved a minute silently lost its alerts. If nothing matches, the page and the log say so.
- **Fix:** when an evening train was cancelled, the buses home were hidden behind *Other ways to get there*, which also asked for a Trafiklab key you may already have.
- **Fix:** around midnight, an arrival at 00:15 was sorted before (and marked faster than) one at 23:50.
- **Fix:** the history file was rewritten every minute even when nothing had changed. It is now written only on changes, which spares SD cards.
- **Fix:** the example dashboard card showed the weekday sensors on days off. The example notification now covers the evening train too.

## 1.10.0
- **Other ways to get there.** One card with trains and buses together on a time axis, sorted by when you *arrive*: each option shows departure, a bar to its arrival time, the walk there and *when to leave*; the fastest one you can still make is marked, and the bottom line says "Leave 06:56 for bus 115 · arrives 07:25". It opens by itself when your train is cancelled or very late (looking before and after it); on a normal day it's a closed card that fetches when you tap it. Tap a train to see its stops, tap a bus to see its stops and times. Buses need the Trafiklab key; only buses that really reach the city are shown.
- New settings *walk_to_station_minutes* and *walk_to_bus_minutes*.
- The cancellation push now names the fastest way: *❌ 07:20 är inställt … Snabbast: buss 115 07:00, framme 07:25.*

## 1.9.3
- **Calmer pushes.** The app now decides when something is worth a notification and publishes it as `alert_id`, `alert_kind`, `alert_title`, `alert_message` and `alert_train` (they change only when a push is due). For your usual trains: cancelled, track change and a new disruption come at once (once each); "late" comes when it reaches your threshold and then only when it is **5 min worse** than the last push (setting *alert_step_minutes*), never for small ups and downs; an estimate must hold for **two polls in a row** first and uses the low end of its usual range; at most one delay push every 5 minutes; "on time again" only once, after a push. Nothing is resent after a restart. The example automation (`examples/train_delay_notification.yaml`) is now a few lines that just send the alert — **replace your old one with it**.
- **Fairer accuracy.** The first estimate a train got is scored now (before, it was overwritten until 2 stops away, which flattered it). The page shows accuracy per distance (before it started, 5+ stops, 3–4 stops, 2 stops; app and Trafikverket side by side) and how often a "likely late" push was right (the train really left late). New sensor attributes `push_accuracy` and `pushes_scored`. Old trips count as "2 stops away".
- **Catch-up.** Until a train has enough history of its own, the per-stop fallback can now also learn that trains catch up (negative growth per stop), instead of always assuming delays grow.

## 1.9.2
- Once your usual departure has left, the page and sensor move on to the next train in the window (e.g. the 07:38 after your 07:09) instead of staying on the train that already left. When the last train of the window has left, that one stays shown.
- **Tap any train** in *All departures* (or a dot on the timeline) to see it at the top with its stops and arrival times on *Where is the train?*, e.g. an earlier train you took. *Back to the next train* returns. Works with the keyboard too. The route is fetched only for trains the page lists, and cached for a minute (ten once the train has arrived).

## 1.9.1
- Every setting now has a clear name and description in the Configuration tab, in English and Swedish (follows Home Assistant's language), e.g. *Trafiklab API key (bus times)*.
- The bus settings (Trafiklab key, bus lines, your bus stop, city bus stop) are always shown in the form instead of being hidden among unused optional options.

## 1.9.0
- **Train ahead (knock-on).** The app knows the train that leaves your station before yours (up to an hour earlier, also before your window) and learns from the saved day-by-day history how your train does when that one is late. When it is late now, you get *Likely ~N min late* before your train has started, with *The 06:50 train ahead is +8 min. When it is, this train usually ends up +6 min (late 7 of 9 times)*. Works with history saved before this version. New attribute `train_ahead`, method `knock_on`.
- **Confidence.** Estimates show their spread and track record: *usually 4–8 min · right 8 times out of 10*, per kind of estimate when there are 5 or more in the last 30 days. Weather and train-ahead warnings now count in the accuracy too. New attributes `prediction_range`, `prediction_confidence`, `prediction_confidence_percent`; the example notification includes it.
- **No bikes.** Trafikverket's *Ingen cykel* / *Inga cyklar* notes (OtherInformation) are shown as a 🚲 tag on the train. New attributes `no_bike`, `bike_note`, `no_bike_usual`, and a new example automation, `examples/bike_notification.yaml`, that pushes to your phone when one of your usual trains doesn't take bikes (no repeats on refresh or restart). Tested end to end in Home Assistant.

## 1.8.1
- **Bus times close to live:** departures every minute and each bus's arrival every 2 minutes during a cancellation (every 3 on the weekend tab, every 15 at night).
- The Trafiklab budget is now counted over the last 30 days, like Trafiklab does, with the new option `trafiklab_calls_per_30_days` (80,000 by default; today's bronze keys allow 100,000). Past half of it the app asks half as often, past 80 % a quarter as often, and it never goes over. A normal month uses about 20,000.
- Fix: the weekend tab asked Trafiklab every minute for a new hour instead of reusing its cached answer.

## 1.8.0
- **Bus instead.** When your train is cancelled, a card shows the buses around that time, before and after: from your stop to the city in the morning, from the city home in the evening. The weekend tab to the city shows the next buses too. Real-time departures, delays, cancellations, arrival time and stop letter come from Trafiklab's Realtime APIs (UL's official open data); add a free key as `trafiklab_key`.
- Buses that turn around and change number (a 110 from the city coming back as a 115) are handled: each bus's actual list of stops decides whether it goes the right way, not the number or the sign.
- The card stays for `bus_window_minutes` after a cancelled usual train, even when the main card has moved on. Buses that have left are dimmed.
- New options `trafiklab_key`, `bus_lines`, `bus_stop`, `bus_city_stop`, `bus_window_minutes`. New attributes `buses`, `next_bus`, `next_bus_arrives`; the example notification adds the next bus to the *cancelled* message.
- Calls to Trafiklab are cached and capped. The key is never logged or shown.

## 1.7.1
Found by a full test round: fuzzing with broken Trafikverket, SMHI and history data, a performance test with a year of history, and an end-to-end run with the real app, Mosquitto and Home Assistant 2026.2 with the example notification automation.

- **Fix: no stale notification on Monday morning.** With MQTT, a weekday sensor coming back after the weekend briefly showed Friday's retained state, so the notification automation could repeat Friday's delay. The state is now sent before the sensor comes online, and the retained state is cleared when it goes offline.
- **Fix:** a weather warning on its own no longer turns an unrelated traffic event into a red disruption and a 🚧 notification. Only real delays and cancellations (or a live estimate from the train's position) do.
- **Fix:** a damaged or hand-edited history file could make the page fail to load. The history is now checked when it's read, written safely (fsync), and a damaged file is kept aside as `history.json.broken-…`.
- **Fix:** one malformed train from Trafikverket made the whole trip show an error. Such trains are now skipped (and counted in the log). The same goes for odd rows in SMHI's forecast.
- A station name Trafikverket doesn't know now says *no station called 'X' at Trafikverket, check the spelling* instead of *IndexError*.
- Usual departures like `7:12` or `06:42; 07:12` now match the timetable's `07:12`.
- **Security:** the page only answers Home Assistant's ingress gateway, with a Content Security Policy, `nosniff` and no-referrer headers, no Python version in the server header, and a generic error instead of internal details. Values in Trafikverket queries are XML-escaped.
- **Options are validated:** times must look like `06:30`, usual departures like `06:42,07:12`, and `delay_threshold_minutes` (0–60), `delay_growth_per_stop` (0–10) and `history_days` (0–60) have limits.
- Faster: the history file is parsed once per change instead of on every lookup (a refresh with a full year of history went from about 0.5 to 0.25 seconds).

## 1.7.0
- **Weather and leaf fall.** The app gets SMHI's open forecast for your station (no key) and recognises snow, leaves on the line (Trafikverket's leaf-slip season, weeks 36–46, with damp rails or wind), hard frost, strong wind and heavy rain. Learned trips are tagged with their weather, and once there are enough trips the app shows how much later your trains usually are in that weather, uses trips in the same weather first for the live estimate, and warns *Likely ~N min late* before the train has started (`prediction_method: outlook`). New option `weather` (on by default). New attributes `weather`, `weather_conditions`, `weather_extra_minutes`.
- **Disruptions only when they hit you.** An event now only counts as a disruption when it is active during the rest of today's travel window and your trains are late, likely late or cancelled. Trafikverket often marks whole lines as affected (the Arlanda power fault on 3 December listed Storvreta), so everything else is shown as a grey *Traffic info on the line* row and in the new `nearby_disruptions` attribute. Planned works that start later in your window are included.
- **Monthly report.** A new card with the share of your usual trains on time, the average delay and cancellations per month, and the attributes `punctuality_percent`, `punctuality_avg_delay`, `punctuality_cancelled`, `punctuality_trips` and `punctuality_month`. Days older than 60 are kept as monthly totals instead of being deleted.
- Sensors for trips that don't run today are now *unavailable* instead of `no_service` (with MQTT through an availability topic).

## 1.6.3
- The log now says at startup whether MQTT is on or off, and prints one line per sensor the first time it is published over MQTT (or that no broker was found). Before, a working MQTT setup logged nothing.

## 1.6.2
- A disruption whose expected end has passed now disappears after 30 minutes if Trafikverket hasn't updated it, instead of 3 hours, so a fault fixed during the night doesn't still warn you in the morning. Checked against a live Trafikverket event (an Arlanda power fault, 3 December 2026).

## 1.6.1
- **Fix: traffic disruptions.** Trafikverket retired `TrainMessage` in September 2025, so 1.6.0 got *HTTP 400* and showed no disruptions. They now come from its replacement, `OperativeEvent` (namespace `ols.open`). Events Trafikverket still lists as ongoing long after their expected end are left out.
- The log now shows Trafikverket's own reason when it refuses a query, for example `HTTP 400: ObjectType 'X' does not exists`, instead of only `HTTP Error 400: Bad Request`.

## 1.6.0
- **Traffic disruptions**: Trafikverket's traffic messages for the stations on your route, in a red card and as the `disruption` and `disruptions` sensor attributes. Option `disruptions`.
- **Track changes**: the main card and the sensor (`track`, `track_changed`, `previous_track`) show when your train moves to another track.
- **Prediction accuracy**: the app compares its early estimate (2+ stops away) and Trafikverket's estimate at the same moment with the real departure, and shows how often each was within ±2 minutes over 30 days. Sensor attributes `prediction_accuracy` and `prediction_accuracy_trips`.
- **Swedish**: `language: sv` translates the page, position texts, sensor texts, tab and holiday names.
- **Longer memory**: `learned_trips_max` (default 1000, was a fixed 400).
- **MQTT entities** (opt-in, `mqtt: true`): a *Morning Train* device with real entities that keep the same IDs, survive restarts and can be renamed. Uses the Mosquitto app automatically. State and attributes are sent in one message, so automations never see a new state with old attributes.
- Example automation: early-warning, track-change and disruption notifications.
- Tests run on GitHub on every push. 77 tests, including a fake MQTT broker.
- Dropped the deprecated `armv7` platform.

## 1.5.1
- Includes the 1.3.1 fixes, which 1.4.0 and 1.5.0 didn't have: weekend tabs named after your stations, and timeline labels that don't overlap.
- The "Usually X–Y min" range no longer breaks across lines.
- Tests for both fixes.

## 1.5.0
- The prediction learns: every finished trip is remembered, and the last `history_days` days (default 30) are fetched from Trafikverket at start-up, then yesterday once a day after 03:00.
- Prediction methods in order: same train, same station, per stop, default.
- Trains that are on time upstream but usually lose time later are flagged too.
- New option `history_days`.
- Test suite with a fake Trafikverket API (`tests/`).

## 1.4.0
- Early delay prediction from the actual times at the stations before yours. The main card shows *Likely ~N min late* with the basis, and "Where is the train?" shows the delay at each passed station.
- New sensor attributes `likely_late`, `predicted_delay_minutes`, `predicted_expected`, `prediction_basis`, `prediction_method`. The sensor state still follows Trafikverket.
- New option `delay_growth_per_stop`.

## 1.3.1
- Weekend and holiday tabs are named after your configured destinations instead of always "To Uppsala" and "To Gävle".
- Timeline labels no longer overlap when trains run close together. Your own train's time is always shown; hover a dot for the others.

## 1.3.0
- `usual_departure` accepts several times, e.g. `06:42,07:12`. The app follows the first that hasn't left yet.
- Sensors expose a `usual_departures` attribute.

## 1.2.0
- Weekends and Swedish public holidays: all-day departures toward Uppsala and Gävle.
- New sensors `sensor.to_uppsala_train` and `sensor.to_gavle_train`.

## 1.1.0
- Evening trip: Storvreta to Gävle C, 16:00 to 21:00, with its own sensor and history.
- Morning/Evening switch in the page.

## 1.0.0
- First version: morning departures Storvreta to Uppsala C, live train position, history.

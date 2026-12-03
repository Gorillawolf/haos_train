# Changelog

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

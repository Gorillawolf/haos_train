# Changelog

## 1.3.0
- `usual_departure` accepts several times, e.g. `07:15,07:45`. The app follows the first that hasn't left yet.
- Sensors expose a `usual_departures` attribute.

## 1.2.0
- Weekends and Swedish public holidays: all-day departures toward Uppsala and Gävle.
- New sensors `sensor.to_uppsala_train` and `sensor.to_gavle_train`.

## 1.1.0
- Evening trip: Storvreta to Gävle C, 16:00 to 21:00, with its own sensor and history.
- Morning/Evening switch in the page.

## 1.0.0
- First version: morning departures Storvreta to Uppsala C, live train position, history.

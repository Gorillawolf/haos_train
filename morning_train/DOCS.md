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

Station names must match Trafikverket's names exactly (for example `Uppsala C`, `Gävle C`).

## Sensors

| Sensor | When it updates |
|---|---|
| `sensor.morning_train` | Weekdays, morning window |
| `sensor.evening_train` | Weekdays, evening window |
| `sensor.to_uppsala_train` | Weekends and public holidays |
| `sensor.to_gavle_train` | Weekends and public holidays |

State is `on_time`, `delayed`, `cancelled` or `no_service`, as reported by Trafikverket. Attributes: `planned`, `expected`, `delay_minutes`, `destination`, `from`, `to`, `usual_departures`, and the app's own estimate: `likely_late`, `predicted_delay_minutes`, `predicted_expected`, `prediction_basis`, `prediction_method`.

## Early delay prediction

Trafikverket often updates the delay for your station late. The app looks at the actual times at the stations before yours and estimates the delay early. The main card then says *Likely ~N min late*, with the report it is based on, and "Where is the train?" shows how late the train was at each station it has passed.

The estimate learns from every finished trip, and from the last `history_days` days fetched from Trafikverket at start-up (then once a day after 03:00). It prefers, in order: how this same train usually develops from where it was last seen (4+ days of history), all trips past that station, the average growth per stop, and finally `delay_growth_per_stop`. The log line `backfill: {...}` shows how much history was found.

The sensor state still follows Trafikverket, so existing automations keep working. Learned trips are stored in the app's private storage and never leave Home Assistant.

## Weekends and public holidays

On Saturdays, Sundays and Swedish public holidays (Christmas Eve, Midsummer Eve and New Year's Eve included) the app shows all-day departures in both directions instead of the commute windows.

## Troubleshooting

Open the **Log** tab. A wrong API key or station name shows up there as an error from Trafikverket.

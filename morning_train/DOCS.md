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
| `usual_departure` | | Your train(s), e.g. `07:15,07:45`. The app follows the first that hasn't left yet |
| `evening_to_station` | Gävle C | Evening destination |
| `evening_start` / `evening_end` | 16:00 / 21:00 | Evening time window |
| `evening_usual_departure` | | Your evening train(s) |
| `dayoff_start` / `dayoff_end` | 00:00 / 23:59 | Window on weekends and public holidays |
| `delay_threshold_minutes` | 2 | Minutes late before a train counts as delayed |

Station names must match Trafikverket's names exactly (for example `Uppsala C`, `Gävle C`).

## Sensors

| Sensor | When it updates |
|---|---|
| `sensor.morning_train` | Weekdays, morning window |
| `sensor.evening_train` | Weekdays, evening window |
| `sensor.to_uppsala_train` | Weekends and public holidays |
| `sensor.to_gavle_train` | Weekends and public holidays |

State is `on_time`, `delayed`, `cancelled` or `no_service`. Attributes: `planned`, `expected`, `delay_minutes`, `destination`, `from`, `to`, `usual_departures`.

## Weekends and public holidays

On Saturdays, Sundays and Swedish public holidays (Christmas Eve, Midsummer Eve and New Year's Eve included) the app shows all-day departures in both directions instead of the commute windows.

## Troubleshooting

Open the **Log** tab. A wrong API key or station name shows up there as an error from Trafikverket.

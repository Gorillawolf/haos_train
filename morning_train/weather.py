"""SMHI's forecast, and an hourly log of the conditions that slow trains down."""
import json
import os
import time
import urllib.request
from datetime import datetime, timedelta

from common import FROM, O, TZ, get_json
from trafikverket import coords, sig
from history import HIST_LOCK, load_hist, read_hist, save_hist

WEATHER_ON = O.get("weather", True) is not False
SMHI = ("https://opendata-download-metfcst.smhi.se/api/category/snow1g/version/1/geotype/point/"
        "lon/{lon}/lat/{lat}/data.json")
LEAF_WEEKS = (36, 46)      # Trafikverket's leaf-slip season (spårhalka), ISO weeks
WX_FLAGS = ("snow", "leaves", "cold", "wind", "rain")
# SMHI symbol_code: 12-14 sleet showers, 15-17 snow showers, 22-24 sleet, 25-27 snowfall
SNOW_SYMBOLS = {12, 13, 14, 15, 16, 17, 22, 23, 24, 25, 26, 27}
WX_KEEP_DAYS = 45
_wx = {"key": None, "at": 0.0, "rows": [], "error": None}


def weather_flags(day, temp, gust, precip, rh, symbol):
    """The conditions known to slow trains down, from one forecast hour."""
    wet = (precip or 0) >= 0.1
    try:
        symbol = int(symbol)
    except (TypeError, ValueError):
        symbol = None
    snow = symbol in SNOW_SYMBOLS or (wet and temp is not None and temp <= 0.5)
    f = []
    if snow:
        f.append("snow")
    if LEAF_WEEKS[0] <= day.isocalendar()[1] <= LEAF_WEEKS[1] and (wet or (rh or 0) >= 90 or (gust or 0) >= 10):
        f.append("leaves")      # leaf-fall season and damp rails or wind bringing leaves down
    if temp is not None and temp <= -10:
        f.append("cold")
    if gust is not None and gust >= 15:
        f.append("wind")
    if not snow and (precip or 0) >= 2:
        f.append("rain")
    return f


def _summary(when, d):
    gust = d.get("wind_speed_of_gust", d.get("wind_speed"))
    return {"time": when.strftime("%H:%M"), "temp": d.get("air_temperature"), "wind": d.get("wind_speed"),
            "gust": d.get("wind_speed_of_gust"), "precip": d.get("precipitation_amount_mean"),
            "humidity": d.get("relative_humidity"), "symbol": d.get("symbol_code"),
            "flags": weather_flags(when.date(), d.get("air_temperature"), gust, d.get("precipitation_amount_mean"),
                                   d.get("relative_humidity"), d.get("symbol_code"))}


def weather_point():
    """Where to get the weather for: my station, or else Home Assistant's home location."""
    try:
        c = coords.get(sig(FROM))
    except Exception:
        c = None
    if c:
        return c
    tok = os.environ.get("SUPERVISOR_TOKEN")
    if tok and "home" not in _wx:
        try:
            req = urllib.request.Request("http://supervisor/core/api/config", headers={"Authorization": f"Bearer {tok}"})
            with urllib.request.urlopen(req, timeout=10) as r:
                cfg = json.load(r)
            _wx["home"] = (float(cfg["latitude"]), float(cfg["longitude"]))
        except Exception:
            _wx["home"] = None
    return _wx.get("home")


def forecast():
    """SMHI's hourly point forecast [(time, data)], cached for 30 minutes. Each fetch also logs the conditions hour by
    hour, so trips learned later (also next night's backfill) know what the weather was when they ran."""
    if not WEATHER_ON:
        return []
    c = weather_point()
    if not c:
        return []
    if _wx["key"] == c and time.time() - _wx["at"] < 1800:
        return _wx["rows"]
    _wx.update(key=c, at=time.time())
    try:
        d = get_json(SMHI.format(lat=round(c[0], 4), lon=round(c[1], 4)))
        rows = []
        for e in d.get("timeSeries") or d.get("timeseries") or []:
            try:
                tm, data = e.get("time") or e.get("validTime"), e.get("data")
                if isinstance(tm, str) and isinstance(data, dict):
                    when = datetime.fromisoformat(tm.replace("Z", "+00:00")).astimezone(TZ)
                    rows.append((when, {k: v for k, v in data.items()
                                        if isinstance(v, (int, float)) and not isinstance(v, bool) and v != 9999}))
            except (ValueError, AttributeError, TypeError):
                continue
        rows.sort(key=lambda r: r[0])
        _wx["rows"] = rows
        if not _wx.get("ok"):
            print(f"SMHI weather: {len(rows)} forecast hours for {c[0]:.2f},{c[1]:.2f}")
            _wx["ok"] = True
        if _wx["error"]:
            print("SMHI weather working again")
        _wx["error"] = None
        log_weather(rows)
    except Exception as e:
        if str(e) != _wx["error"]:
            print("SMHI weather failed:", e)
        _wx["error"] = str(e)
        _wx["at"] = time.time() - 1500          # try again in 5 minutes
    return _wx["rows"]


def log_weather(rows):
    """Keep the forecast's first 30 hours, hour by hour. Past hours drop out of SMHI's answer, so each hour keeps the
    last forecast made before it happened (the closest thing to what the weather really was)."""
    if not rows:
        return
    first = rows[0][0]
    new = {r[0].strftime("%Y-%m-%dT%H"): _summary(r[0], r[1])["flags"]
           for r in rows if r[0] <= first + timedelta(hours=30)}
    with HIST_LOCK:
        h = load_hist()
        log = h.setdefault("_weather", {})
        if all(log.get(k) == v for k, v in new.items()):
            return
        log.update(new)
        cut = (first.date() - timedelta(days=WX_KEEP_DAYS)).isoformat()
        for k in [k for k in log if k < cut]:
            del log[k]
        save_hist(h)


def weather_at(when):
    """Logged conditions (list of flags) for the hour nearest `when`, or None if the weather wasn't known then."""
    if not when:
        return None
    k = (when + timedelta(minutes=30)).strftime("%Y-%m-%dT%H")
    return read_hist().get("_weather", {}).get(k)


def conditions(when):
    """Forecast for the hour nearest `when` (within 3 hours), with the condition flags."""
    if not when:
        return None
    near = [r for r in forecast() if abs((r[0] - when).total_seconds()) <= 3 * 3600]
    if not near:
        return None
    tm, d = min(near, key=lambda r: abs((r[0] - when).total_seconds()))
    return _summary(tm, d)

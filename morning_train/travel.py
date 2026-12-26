"""Other ways to get there: buses (UL via Trafiklab) and trains, sorted by arrival."""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
from datetime import datetime, time as dtime, timedelta

from common import (
    DATA, FROM, O, T, THRESH, TZ, UP, WORK_TRIPS, _hm_dt, _near, _public, focus, get_json, hm, lock, opt, state,
    trips_for, usual_match)
from trafikverket import TrafikverketError, train_arrivals

TL = "https://realtime-api.trafiklab.se/v1"
TL_KEY = opt("trafiklab_key")
BUS_ON = bool(TL_KEY)
BUS_LINES = [x.strip() for x in opt("bus_lines").replace(";", ",").split(",") if x.strip()]   # empty: every line
BUS_STOP = opt("bus_stop", FROM)
BUS_CITY = opt("bus_city_stop", UP[:-2] + " Centralstation" if UP.endswith(" C") else UP)
BUS_WINDOW = max(5, min(90, int(O.get("bus_window_minutes") or 30)))
TL_LIMIT = max(100, int(O.get("trafiklab_calls_per_30_days") or 80000))   # Trafiklab counts the last 30 days
BUS_FILE = os.path.join(DATA, "trafiklab.json")
_bus = {"dep": {}, "trips": {}, "error": None, "limit_noted": None, "lock": threading.Lock()}


def _bus_store():
    try:
        with open(BUS_FILE) as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _bus_save(d):
    tmp = BUS_FILE + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(d, fh)
    os.replace(tmp, BUS_FILE)


def _tl_days(d, today):
    days = d.get("days") if isinstance(d.get("days"), dict) else {}
    cut = (today - timedelta(days=29)).isoformat()
    return {k: v for k, v in days.items() if isinstance(k, str) and k >= cut and isinstance(v, int)}


def tl_used(today=None):
    """Trafiklab calls in the last 30 days (today included), like Trafiklab counts them."""
    return sum(_tl_days(_bus_store(), today or datetime.now(TZ).date()).values())


def tl_slowdown():
    """1 normally; 2 past half the 30-day budget and 4 past 80 %, so the budget lasts instead of running out."""
    used = tl_used() / TL_LIMIT
    return 1 if used < .5 else 2 if used < .8 else 4


def tl_get(path):
    """One Trafiklab call, counted against the 30-day budget. The key goes only into this request, never the log."""
    today = datetime.now(TZ).date()
    with _bus["lock"]:
        d = _bus_store()
        days = _tl_days(d, today)
        if sum(days.values()) >= TL_LIMIT:
            if _bus["limit_noted"] != today:
                print(f"Trafiklab: {TL_LIMIT} calls in the last 30 days, bus times paused until older days drop off")
                _bus["limit_noted"] = today
            raise TrafikverketError("Trafiklab call budget for the last 30 days used up")
        days[today.isoformat()] = days.get(today.isoformat(), 0) + 1
        d["days"] = days
        d.pop("calls", None)
        _bus_save(d)
    sep = "&" if "?" in path else "?"
    return get_json(f"{TL}/{path}{sep}key={urllib.parse.quote(TL_KEY)}")


def tl_time(v):
    """Trafiklab times are Swedish local time without a zone."""
    if not isinstance(v, str) or not v:
        return None
    d = datetime.fromisoformat(v)
    return d.replace(tzinfo=TZ) if d.tzinfo is None else d.astimezone(TZ)


def bus_area(name):
    """Trafiklab area (rikshållplats) for a stop name, looked up once and remembered."""
    d = _bus_store()
    areas = d.get("areas") if isinstance(d.get("areas"), dict) else {}
    if name in areas:
        return areas[name]
    res = tl_get(f"stops/name/{urllib.parse.quote(name)}")
    groups = [g for g in res.get("stop_groups") or [] if isinstance(g, dict) and g.get("id")]
    if not groups:
        raise TrafikverketError(f"no bus stop called '{name}' at Trafiklab, check bus_stop / bus_city_stop")
    exact = [g for g in groups if str(g.get("name", "")).lower() == name.lower()]
    buses = [g for g in groups if "BUS" in [str(m).upper() for m in g.get("transport_modes") or []]]
    g = (exact or buses or groups)[0]
    area = {"id": str(g["id"]), "name": str(g.get("name") or name)}
    print(f"Trafiklab: bus stop '{name}' is {area['name']} ({area['id']})")
    with _bus["lock"]:
        d = _bus_store()
        d.setdefault("areas", {})[name] = area
        _bus_save(d)
    return area


def bus_departures(area_id, start, ttl):
    """Trafiklab's departures for one hour from `start`, cached for `ttl` seconds."""
    key = (area_id, start.strftime("%Y-%m-%dT%H:%M"))
    hit = _bus["dep"].get(key)
    if hit and time.time() - hit[0] < ttl * tl_slowdown():
        return hit[1]
    res = tl_get(f"departures/{urllib.parse.quote(area_id)}/{key[1]}")
    deps = [d for d in res.get("departures") or [] if isinstance(d, dict)]
    _bus["dep"] = {k: v for k, v in _bus["dep"].items() if time.time() - v[0] < 3600}
    _bus["dep"][key] = (time.time(), deps)
    return deps


def bus_trip(trip_id, start_date, ttl=180):
    """All stops of one bus trip: this is what tells whether it really goes to the city or away from it, whatever
    number it shows (110 from Uppsala turns around in Storvreta as a 115 back, and the other way). It also has the
    live arrival time, so it's refreshed every `ttl` seconds."""
    key = (str(trip_id), str(start_date))
    hit = _bus["trips"].get(key)
    if hit and time.time() - hit[0] < ttl * tl_slowdown():
        return hit[1]
    res = tl_get(f"trips/{urllib.parse.quote(key[0])}/{urllib.parse.quote(key[1])}")
    calls = [c for c in res.get("calls") or [] if isinstance(c, dict)]
    _bus["trips"] = {k: v for k, v in _bus["trips"].items() if time.time() - v[0] < 7200}
    _bus["trips"][key] = (time.time(), calls)
    return calls


def _call_area(c):
    st = c.get("stop") if isinstance(c.get("stop"), dict) else {}
    return str(st.get("area_id") or ""), str(st.get("name") or "")


def _reaches(calls, origin, dest, sched):
    """Arrival (planned, expected, cancelled) at `dest` after this bus leaves `origin`, or None if it never gets there."""
    start = None
    for i, c in enumerate(calls):
        area, _ = _call_area(c)
        if area == origin["id"] or tl_time(c.get("scheduledDeparture")) == sched:
            start = i
            break
    if start is None:
        return None
    for c in calls[start + 1:]:
        area, name = _call_area(c)
        if area == dest["id"] or name.lower().startswith(dest["name"].lower()):
            a, r = tl_time(c.get("scheduledArrival") or c.get("scheduledDeparture")), \
                tl_time(c.get("realtimeArrival") or c.get("realtimeDeparture"))
            return a, r or a, c.get("arrivalCanceled") is True
    return None


def buses(to_city, around, before, after, limit=4, ttl=60, trip_ttl=180):
    """Buses between my stop and the city, leaving from `before` minutes before `around` to `after` minutes after.
    to_city=True: from my stop to the city (morning); False: from the city to my stop (evening)."""
    a, b = bus_area(BUS_STOP), bus_area(BUS_CITY)
    origin, dest = (a, b) if to_city else (b, a)
    lo, hi = around - timedelta(minutes=before), around + timedelta(minutes=after)
    found, seen = [], set()
    # Ask from the quarter hour, so the same question (and its cached answer) is reused minute after minute
    start = lo.replace(minute=lo.minute - lo.minute % 15, second=0, microsecond=0)
    while start < hi and len(found) < limit:                 # Trafiklab answers one hour at a time
        for d in bus_departures(origin["id"], start, ttl):
            try:
                route = d.get("route") or {}
                if str(route.get("transport_mode") or "").upper() != "BUS":
                    continue
                line = str(route.get("designation") or "")
                if BUS_LINES and line not in BUS_LINES:
                    continue
                sched = tl_time(d.get("scheduled"))
                if not sched or not (lo <= sched <= hi):
                    continue
                trip = d.get("trip") or {}
                tid = (str(trip.get("trip_id")), str(trip.get("start_date")))
                if tid in seen:
                    continue
                seen.add(tid)
                real = tl_time(d.get("realtime")) or sched
                arr = None
                try:
                    arr = _reaches(bus_trip(*tid, ttl=trip_ttl), origin, dest, sched)
                    if arr is None:
                        continue                              # this bus goes the other way
                except TrafikverketError:
                    raise
                except Exception:
                    # trip details unavailable: fall back to the sign on the bus
                    if dest["name"].split()[0].lower() not in str(route.get("direction") or "").lower():
                        continue
                plat = d.get("realtime_platform") or d.get("scheduled_platform") or {}
                found.append({
                    "line": line, "planned": sched.strftime("%H:%M"), "expected": real.strftime("%H:%M"),
                    "delay": max(0, round((real - sched).total_seconds() / 60)),
                    "cancelled": d.get("canceled") is True,
                    "arrives": arr and arr[1].strftime("%H:%M"), "arrival_cancelled": bool(arr and arr[2]),
                    "stop": str((d.get("stop") or {}).get("name") or origin["name"]),
                    "platform": str(plat.get("designation")) if plat.get("designation") else None,
                    "direction": str(route.get("direction") or ""), "trip": list(tid), "_t": sched.isoformat()})
            except (TypeError, ValueError, AttributeError):
                continue
        start += timedelta(minutes=60)
    found.sort(key=lambda x: x["_t"])
    for x in found:
        x.pop("_t")
    return found[:limit]


def cancelled_train(tr, f, trains, now):
    """The cancelled train to show buses for: the shown train if it is cancelled, otherwise one of your usual trains
    that was cancelled a little while ago (the card has moved on to the next train, but you still need a bus)."""
    if f and f["status"] == "cancelled":
        return f
    picks = usual_match(tr["usual"], [x["planned"] for x in trains or []])
    for x in sorted(trains or [], key=lambda x: x["minutes"], reverse=True):
        planned = datetime.combine(now.date(), hm(x["planned"]), TZ)
        if x["status"] == "cancelled" and x["planned"] in picks and planned <= now <= planned + timedelta(minutes=BUS_WINDOW):
            return x
    return None


def bus_error(e):
    """What went wrong with the bus times, in words that help."""
    if isinstance(e, TrafikverketError):
        return str(e)
    if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403):
        return "Trafiklab didn't accept the key, check trafiklab_key"
    if isinstance(e, urllib.error.HTTPError) and e.code == 429:
        return "Trafiklab's call limit for the key is reached"
    return f"{type(e).__name__}: {e}"


def bus_card(tr, f, now, trains=None):
    """What the trip shows about buses: around a cancelled train (both before and after it), and on the weekend tab
    to the city the next buses. None when buses aren't relevant (or no Trafiklab key)."""
    if not BUS_ON:
        return None
    to_city = tr["to"] == UP
    gone = tr in WORK_TRIPS and cancelled_train(tr, f, trains, now)
    night = dtime(0, 30) <= now.time() < dtime(5, 0)       # hardly any buses: no need to ask every minute
    if tr["key"] == "to_uppsala":
        reason, around, before, after = "next", now, 0, 60 - now.minute % 15   # one Trafiklab hour
        ttl, trip_ttl = (900, 900) if night else (60, 180)
    elif gone:
        around = datetime.combine(now.date(), hm(gone["planned"]), TZ)
        if now > around + timedelta(minutes=BUS_WINDOW):
            return None
        reason, before, after = "cancelled", BUS_WINDOW, BUS_WINDOW
        ttl, trip_ttl = 60, 120                             # Trafiklab itself refreshes every 60 seconds
        if tr["key"] == "evening":
            to_city = False                                    # evening: the bus home from the city
    else:
        return None
    card = {"reason": reason, "around": around.strftime("%H:%M"), "to_city": to_city,
            "from": BUS_STOP if to_city else BUS_CITY, "to": BUS_CITY if to_city else BUS_STOP,
            "lines": BUS_LINES, "list": [], "error": None}
    try:
        card["list"] = buses(to_city, around, before, after, ttl=ttl, trip_ttl=trip_ttl)
        for x in card["list"]:      # already left (also the ones before the cancelled train, once the time has come)
            x["gone"] = _near(now, x["expected"]) < now - timedelta(minutes=1)
        if _bus["error"]:
            print("Trafiklab working again")
        _bus["error"] = None
    except Exception as e:
        msg = bus_error(e)
        if msg != _bus["error"]:
            print(tr["key"], "bus times failed:", msg)
        _bus["error"] = msg
        card["error"] = msg
    return card


WALK_STATION = max(0, min(60, int(O.get("walk_to_station_minutes") or 0)))
WALK_BUS = max(0, min(60, int(O.get("walk_to_bus_minutes") or 0)))
_opt_cache = {}          # (trip key, day) -> (at, card): what the page asked for on a normal day


def trouble_train(tr, f, trains, now):
    """The train that needs a plan B: one of yours cancelled (also a little while ago), or the shown one very late
    (at least max(10, 2 x threshold) min, by Trafikverket or by the app's estimate)."""
    gone = cancelled_train(tr, f, trains, now)
    if gone:
        return gone, "cancelled"
    bad = max(10, 2 * THRESH)
    if f and not f["departed"]:
        p = f.get("prediction") if f.get("likely_late") else None
        if f["delay"] >= bad or (p and p["delay"] >= bad):
            return f, "late"
    return None, None


def travel_options(tr, f, trains, now, with_buses=True):
    """Every way to get there soon, trains and buses together, sorted by when you ARRIVE: from each option the
    expected departure, the arrival, the walk there and when to leave home. The fastest reachable one is marked.
    Around a train in trouble (cancelled or very late) it looks before and after that train; otherwise ahead from
    now. Buses only towards the city (to_station), where the Trafiklab stops are set up."""
    day = now.date()
    bad, reason = trouble_train(tr, f, trains, now)
    around = _hm_dt(day, bad["planned"]) if bad else now
    items = []
    soon = [x for x in trains if x is bad or (x["status"] != "cancelled" and not x["departed"]
                                               and _near(_hm_dt(day, x["planned"]), x["expected"]) >= now)]
    soon = sorted(soon, key=lambda x: x["minutes"])[:5]
    arr = {}
    if soon:
        try:
            arr = train_arrivals(tr, day, _hm_dt(day, soon[0]["planned"]) - timedelta(minutes=5),
                                 _near(_hm_dt(day, soon[-1]["planned"]), soon[-1]["expected"]))
        except Exception as e:
            print(tr["key"], "arrival times failed:", e)
    for x in soon:
        a = arr.get(str(x["id"]))
        depart = _near(_hm_dt(day, x["planned"]), x["expected"])
        leave = depart - timedelta(minutes=WALK_STATION)
        items.append({"mode": "train", "id": str(x["id"]), "line": None, "planned": x["planned"],
                      "depart": x["expected"], "delay": x["delay"], "cancelled": x["status"] == "cancelled",
                      "arrive": a[1] if a else None, "arrive_planned": a[0] if a else None,
                      "where": x.get("track"), "walk": WALK_STATION, "leave": leave.strftime("%H:%M"),
                      "reachable": leave >= now - timedelta(minutes=1), "no_bike": bool(x.get("no_bike")),
                      "likely": (x.get("prediction") or {}).get("delay") if x.get("likely_late") else None,
                      "mine": x is bad, "_dep": depart, "_arr": _near(depart, a and a[1])})
    bus_err = None
    bus_trip_ = tr["to"] == UP and tr["key"] != "evening"        # the bus stops are only set up towards the city
    if with_buses and BUS_ON and bus_trip_:
        try:
            before = BUS_WINDOW if bad else 0
            for b in buses(True, around, before, 60 if not bad else BUS_WINDOW + 15, limit=5):
                depart = _near(around, b["expected"])
                leave = depart - timedelta(minutes=WALK_BUS)
                items.append({"mode": "bus", "id": f'{b["trip"][0]}:{b["trip"][1]}', "line": b["line"],
                              "planned": b["planned"], "depart": b["expected"], "delay": b["delay"],
                              "cancelled": b["cancelled"] or b.get("arrival_cancelled", False),
                              "arrive": b["arrives"], "arrive_planned": None, "where": b["platform"],
                              "stop": b["stop"], "walk": WALK_BUS, "leave": leave.strftime("%H:%M"),
                              "reachable": leave >= now - timedelta(minutes=1), "no_bike": False, "likely": None,
                              "mine": False, "trip": b["trip"], "_dep": depart, "_arr": _near(depart, b["arrives"])})
        except Exception as e:
            bus_err = bus_error(e)
    items.sort(key=lambda o: (o["cancelled"] or not o["reachable"], o["_arr"] is None, o["_arr"] or o["_dep"], o["_dep"]))
    items = [_public(o) for o in items]
    best = next((o for o in items if not o["cancelled"] and o["reachable"] and o["arrive"] and not o["mine"]), None)
    for o in items:
        o["best"] = o is best
    return {"reason": reason, "trouble": bad and bad["planned"], "open": bool(bad), "to": tr["to"],
            "list": items, "best": best and {k: best.get(k) for k in ("mode", "line", "id", "depart", "arrive", "leave",
                                                                        "where", "stop")},
            "bus_error": bus_err, "buses": BUS_ON and bus_trip_, "need_key": bus_trip_ and not BUS_ON,
            "walk_station": WALK_STATION, "walk_bus": WALK_BUS, "updated": now.strftime("%H:%M")}


def best_text(opts):
    """"Fastest: bus 110 07:16, arrives 07:40." for the cancellation push, or None."""
    b = (opts or {}).get("best")
    if not b:
        return None
    what = T("o_bus", x=b["line"]) if b["mode"] == "bus" else T("o_train", x=b["id"])
    return T("o_best", w=what, d=b["depart"], a=b["arrive"])


def options_for_page(key, now):
    """The options card the page asks for on a normal day (collapsed card opened): cached two minutes."""
    tr = next((x for x in trips_for(now.date()) if x["key"] == key), None)
    if not tr:
        return None
    with lock:
        st = state["trips"].get(key) or {}
        if st.get("options"):
            return st["options"]
        trains = list(st.get("trains") or [])
    k = (key, now.date().isoformat())
    hit = _opt_cache.get(k)
    if hit and time.time() - hit[0] < 120:
        return hit[1]
    f = focus(trains, now, tr["usual"])
    card = travel_options(tr, f, trains, now)
    if len(_opt_cache) > 20:
        _opt_cache.clear()
    _opt_cache[k] = (time.time(), card)
    return card


def bus_stops(trip_id, start_date, now):
    """The stops of a bus trip shown in the options (tapped on the page), with planned and expected times."""
    calls = bus_trip(trip_id, start_date, ttl=120)
    out = []
    for c in calls:
        st = c.get("stop") if isinstance(c.get("stop"), dict) else {}
        p = tl_time(c.get("scheduledDeparture") or c.get("scheduledArrival"))
        r = tl_time(c.get("realtimeDeparture") or c.get("realtimeArrival")) or p
        if not p:
            continue
        out.append({"name": str(st.get("name") or "")[:60], "time": r.strftime("%H:%M"),
                    "late": max(0, round((r - p).total_seconds() / 60)), "planned": p.strftime("%H:%M"),
                    "passed": r < now - timedelta(minutes=1)})
    return out

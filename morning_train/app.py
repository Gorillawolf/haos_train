import json, os, re, threading, time, urllib.request
from datetime import date, datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

TZ = ZoneInfo("Europe/Stockholm")
API = "https://api.trafikinfo.trafikverket.se/v2/data.json"
HIST = "/data/history.json"
O = json.load(open("/data/options.json"))
KEY, FROM = O["api_key"], O["from_station"]
THRESH = int(O.get("delay_threshold_minutes", 2))


def opt(k, d=""):
    return (O.get(k) or d).strip()


UP, GAV = opt("to_station", "Uppsala C"), opt("evening_to_station", "Gävle C")
OFF_S, OFF_E = opt("dayoff_start", "00:00"), opt("dayoff_end", "23:59")
WORK_TRIPS = [
    {"key": "morning", "label": "Morning", "sub": f"to {UP}", "from": FROM, "to": UP,
     "start": opt("window_start", "06:30"), "end": opt("window_end", "08:00"),
     "usual": opt("usual_departure"), "before": 7},
    {"key": "evening", "label": "Evening", "sub": f"to {GAV}", "from": FROM, "to": GAV,
     "start": opt("evening_start", "16:00"), "end": opt("evening_end", "21:00"),
     "usual": opt("evening_usual_departure"), "before": 3},
]


def short(station):
    """'Uppsala C' -> 'Uppsala', for tab names."""
    return station[:-2] if station.endswith(" C") else station


OFF_TRIPS = [
    {"key": "to_uppsala", "label": f"To {short(UP)}", "sub": "all day", "from": FROM, "to": UP,
     "start": OFF_S, "end": OFF_E, "usual": "", "before": 7},
    {"key": "to_gavle", "label": f"To {short(GAV)}", "sub": "all day", "from": FROM, "to": GAV,
     "start": OFF_S, "end": OFF_E, "usual": "", "before": 3},
]
TRIPS = WORK_TRIPS + OFF_TRIPS
sigs, lock = {}, threading.Lock()
state = {"trips": {t["key"]: {"trains": [], "route": None, "error": None} for t in TRIPS}, "updated": None}


def easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mo, da = divmod(h + l - 7 * m + 114, 31)
    return date(y, mo, da + 1)


def holidays(y):
    e, one = easter(y), timedelta(days=1)
    ms = date(y, 6, 20) + timedelta((5 - date(y, 6, 20).weekday()) % 7)
    ah = date(y, 10, 31) + timedelta((5 - date(y, 10, 31).weekday()) % 7)
    return {date(y, 1, 1): "New Year’s Day", date(y, 1, 6): "Epiphany", e - 2 * one: "Good Friday",
            e: "Easter Sunday", e + one: "Easter Monday", date(y, 5, 1): "May Day",
            e + 39 * one: "Ascension Day", e + 49 * one: "Whit Sunday", date(y, 6, 6): "National Day",
            ms - one: "Midsummer Eve", ms: "Midsummer Day", ah: "All Saints’ Day",
            date(y, 12, 24): "Christmas Eve", date(y, 12, 25): "Christmas Day",
            date(y, 12, 26): "Boxing Day", date(y, 12, 31): "New Year’s Eve"}


def day_off(d):
    """(is_day_off, label). Weekends and Swedish public holidays (plus the eves, which run Sunday-like service)."""
    h = holidays(d.year).get(d)
    if h:
        return True, h
    if d.weekday() >= 5:
        return True, d.strftime("%A")
    return False, None


def trips_for(d):
    return OFF_TRIPS if day_off(d)[0] else WORK_TRIPS


def hm(s):
    h, m = s.split(":")
    return dtime(int(h), int(m))


def query(xml):
    req = urllib.request.Request(API, data=xml.encode(), headers={"Content-Type": "text/xml; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.load(r)["RESPONSE"]["RESULT"][0]
    return res


def sig(name):
    if name not in sigs:
        res = query(
            f'<REQUEST><LOGIN authenticationkey="{KEY}"/><QUERY objecttype="TrainStation" schemaversion="1.4">'
            f'<FILTER><EQ name="AdvertisedLocationName" value="{name}"/></FILTER>'
            f'</QUERY></REQUEST>')
        sigs[name] = res["TrainStation"][0]["LocationSignature"]
    return sigs[name]


names = {}


def name_of(codes):
    miss = [c for c in set(codes) if c not in names]
    if miss:
        eqs = "".join(f'<EQ name="LocationSignature" value="{c}"/>' for c in miss)
        try:
            res = query(
                f'<REQUEST><LOGIN authenticationkey="{KEY}"/><QUERY objecttype="TrainStation" schemaversion="1.4">'
                f'<FILTER><OR>{eqs}</OR></FILTER></QUERY></REQUEST>')
            for r in res.get("TrainStation", []):
                names[r["LocationSignature"]] = r["AdvertisedLocationName"]
        except Exception as e:
            print("name lookup failed:", e)
    return {c: names.get(c, c) for c in codes}


def t(s):
    return datetime.fromisoformat(s).astimezone(TZ) if s else None


def fetch(day, tr):
    a = datetime.combine(day, hm(tr["start"]), TZ).isoformat()
    b = datetime.combine(day, hm(tr["end"]), TZ).isoformat()
    frm, to = sig(tr["from"]), sig(tr["to"])
    fields = "".join(f"<INCLUDE>{f}</INCLUDE>" for f in (
        "AdvertisedTrainIdent AdvertisedTimeAtLocation EstimatedTimeAtLocation TimeAtLocation Canceled "
        "Deviation ProductInformation ToLocation ViaToLocation TrackAtLocation").split())
    res = query(
        f'<REQUEST><LOGIN authenticationkey="{KEY}"/><QUERY objecttype="TrainAnnouncement" schemaversion="1.9" '
        f'orderby="AdvertisedTimeAtLocation"><FILTER><AND><EQ name="ActivityType" value="Avgang"/>'
        f'<EQ name="LocationSignature" value="{frm}"/><EQ name="Advertised" value="true"/>'
        f'<GTE name="AdvertisedTimeAtLocation" value="{a}"/><LTE name="AdvertisedTimeAtLocation" value="{b}"/>'
        f'</AND></FILTER>{fields}</QUERY></REQUEST>')
    out, seen = [], set()
    for x in res.get("TrainAnnouncement", []):
        dest = [l["LocationName"] for l in (x.get("ToLocation") or []) + (x.get("ViaToLocation") or [])]
        ident = x["AdvertisedTrainIdent"]
        if to not in dest or ident in seen:
            continue
        seen.add(ident)
        adv, est, act = t(x["AdvertisedTimeAtLocation"]), t(x.get("EstimatedTimeAtLocation")), t(x.get("TimeAtLocation"))
        real = act or est or adv
        delay = max(0, round((real - adv).total_seconds() / 60))
        status = "cancelled" if x.get("Canceled") else ("delayed" if delay >= THRESH else "on_time")
        out.append({
            "id": ident, "planned": adv.strftime("%H:%M"), "expected": real.strftime("%H:%M"),
            "minutes": int((adv.hour * 60 + adv.minute)), "delay": delay, "status": status,
            "departed": bool(act), "track": x.get("TrackAtLocation"),
            "product": (x.get("ProductInformation") or [{}])[0].get("Description", "Train"),
            "to": (x.get("ToLocation") or [{}])[-1].get("LocationName", ""),
            "note": ", ".join(d.get("Description", "") for d in (x.get("Deviation") or [])),
        })
    nm = name_of([x["to"] for x in out])
    for x in out:
        x["to"] = nm.get(x["to"], x["to"])
    return out


def route_for(ident, day, tr):
    a = datetime.combine(day, dtime(0, 0), TZ)
    b = a + timedelta(days=1, hours=4)
    fields = "".join(f"<INCLUDE>{f}</INCLUDE>" for f in (
        "LocationSignature ActivityType AdvertisedTimeAtLocation EstimatedTimeAtLocation TimeAtLocation").split())
    res = query(
        f'<REQUEST><LOGIN authenticationkey="{KEY}"/><QUERY objecttype="TrainAnnouncement" schemaversion="1.9" '
        f'orderby="AdvertisedTimeAtLocation"><FILTER><AND><EQ name="AdvertisedTrainIdent" value="{ident}"/>'
        f'<EQ name="Advertised" value="true"/><GTE name="AdvertisedTimeAtLocation" value="{a.isoformat()}"/>'
        f'<LTE name="AdvertisedTimeAtLocation" value="{b.isoformat()}"/></AND></FILTER>{fields}</QUERY></REQUEST>')
    stops, order = {}, []
    for x in res.get("TrainAnnouncement", []):
        loc = x["LocationSignature"]
        if loc not in stops:
            stops[loc] = {}
            order.append(loc)
        stops[loc][x["ActivityType"]] = x
    frm, to = sig(tr["from"]), sig(tr["to"])
    if frm not in order:
        return None
    i_from = order.index(frm)
    i_to = order.index(to) if to in order and order.index(to) > i_from else len(order) - 1
    first = max(0, i_from - tr["before"])
    acted = [i for i, l in enumerate(order) if any(v.get("TimeAtLocation") for v in stops[l].values())]
    last_all = acted[-1] if acted else -1
    sel = order[first:i_to + 1]
    nm = name_of(sel + ([order[last_all]] if 0 <= last_all < first else []))
    items = []
    for loc in sel:
        arr, dep = stops[loc].get("Ankomst"), stops[loc].get("Avgang")
        ref = dep or arr
        planned = t(ref["AdvertisedTimeAtLocation"])
        arr_act = t(arr.get("TimeAtLocation")) if arr else None
        dep_act = t(dep.get("TimeAtLocation")) if dep else None
        est = t(ref.get("EstimatedTimeAtLocation"))
        shown = dep_act or arr_act or est or planned
        state_ = "passed" if (dep_act if dep else arr_act) else ("current" if arr_act else "upcoming")
        items.append({"name": nm[loc], "time": shown.strftime("%H:%M"), "state": state_,
                      "late": max(0, round((shown - planned).total_seconds() / 60)),
                      "mine": loc == frm, "dest": loc == to, "done_after": False})
    for i in range(len(items) - 1):
        items[i]["done_after"] = items[i + 1]["state"] != "upcoming"
    sub = None
    if last_all < 0:
        pos = {"kind": "not_started", "index": -1, "label": "Hasn’t departed yet"}
    elif last_all < first:
        pos = {"kind": "before", "index": -1, "label": f"Further up the line, near {nm[order[last_all]]}"}
    elif last_all > i_to:
        pos = {"kind": "arrived", "index": len(items) - 1, "label": f"Arrived at {items[-1]['name']}"}
    else:
        j = last_all - first
        if items[j]["state"] == "current":
            pos = {"kind": "at", "index": j, "label": f"At {items[j]['name']}"}
        elif j == len(items) - 1:
            pos = {"kind": "arrived", "index": j, "label": f"Arrived at {items[j]['name']}"}
        else:
            pos = {"kind": "between", "index": j, "label": f"Between {items[j]['name']} and {items[j + 1]['name']}"}
    away = i_from - last_all
    if last_all >= 0 and away > 0:
        sub = f"{away} stop{'s' if away != 1 else ''} before {tr['from']}"
    elif last_all >= 0 and last_all == i_from and pos["kind"] == "at":
        sub = f"At {tr['from']} now"
    pos["sub"] = sub
    return {"id": ident, "stops": items, "position": pos}


def load_hist():
    try:
        h = json.load(open(HIST))
    except Exception:
        return {}
    if h and all(re.match(r"\d{4}-\d\d-\d\d$", k) for k in h):
        h = {"morning": h}
    return h


def record(day, key, trains):
    h = load_hist()
    h.setdefault(key, {})[day.isoformat()] = {
        x["id"]: {"planned": x["planned"], "delay": x["delay"], "status": x["status"]} for x in trains}
    for k in h:
        for d in sorted(h[k])[:-60]:
            del h[k][d]
    json.dump(h, open(HIST, "w"))


def usual_list(usual):
    return [u.strip() for u in (usual or "").replace(";", ",").split(",") if u.strip()]


def focus(trains, now, usual=""):
    """The train to show. With several usual departures (e.g. "06:42,07:12"),
    follow the first of them that hasn't left yet; after the last has left, keep showing it."""
    if not trains:
        return None
    cur = now.hour * 60 + now.minute
    mine = [x for x in trains if x["planned"] in usual_list(usual)]
    pool = mine or trains
    for x in pool:
        if not x["departed"] and x["minutes"] + x["delay"] >= cur - 1:
            return x
    return pool[-1]


def history_view(key, usual=""):
    h, rows = load_hist().get(key, {}), []
    for d in sorted(h)[-14:]:
        ts = list(h[d].values())
        order = {"cancelled": 2, "delayed": 1, "on_time": 0}
        mine = [x for x in ts if x["planned"] in usual_list(usual)]
        pick = max(mine or ts, key=lambda x: (order[x["status"]], x["delay"])) if (mine or ts) else None
        rows.append({"date": d, **(pick or {"status": "none", "delay": 0})})
    return rows


def publish(tr, f):
    tok = os.environ.get("SUPERVISOR_TOKEN")
    if not tok:
        return
    body = {"state": f["status"] if f else "no_service", "attributes": {
        "friendly_name": f"{tr['label']} train", "icon": "mdi:train",
        "from": tr["from"], "to": tr["to"], "usual_departures": usual_list(tr["usual"]),
        "planned": f and f["planned"], "expected": f and f["expected"],
        "delay_minutes": f and f["delay"], "destination": f and f["to"]}}
    req = urllib.request.Request(f"http://supervisor/core/api/states/sensor.{tr['key']}_train",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:
        print("HA publish failed:", e)


def refresh(now):
    active_trips = trips_for(now.date())
    for tr in TRIPS:
        if tr not in active_trips:
            publish(tr, None)
    for tr in active_trips:
        s = state["trips"][tr["key"]]
        try:
            trains = fetch(now.date(), tr)
            f = focus(trains, now, tr["usual"])
            route = None
            if f and f["status"] != "cancelled":
                try:
                    route = route_for(f["id"], now.date(), tr)
                except Exception as e:
                    print(tr["key"], "route failed:", e)
            with lock:
                s.update(trains=trains, route=route, error=None)
            if trains:
                record(now.date(), tr["key"], trains)
            publish(tr, f)
        except Exception as e:
            with lock:
                s["error"] = f"{type(e).__name__}: {e}"
            print(tr["key"], "poll failed:", e)
    with lock:
        state["updated"] = now.strftime("%H:%M:%S")


def active(now):
    for tr in trips_for(now.date()):
        s = datetime.combine(now.date(), hm(tr["start"]), TZ) - timedelta(minutes=30)
        e = datetime.combine(now.date(), hm(tr["end"]), TZ) + timedelta(minutes=30)
        if s <= now <= e:
            return True
    return False


def poll():
    while True:
        now = datetime.now(TZ)
        refresh(now)
        time.sleep(60 if active(now) else 600)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.split("?")[0].endswith("/api/status"):
            now = datetime.now(TZ)
            off, label = day_off(now.date())
            with lock:
                trips = {}
                for tr in trips_for(now.date()):
                    st = state["trips"][tr["key"]]
                    trips[tr["key"]] = {**st, "focus": focus(st["trains"], now, tr["usual"]),
                                        "label": tr["label"], "sub": tr["sub"], "from": tr["from"], "to": tr["to"],
                                        "window": [tr["start"], tr["end"]],
                                        "history": history_view(tr["key"], tr["usual"])}
                data = {"trips": trips, "mode": "dayoff" if off else "workday", "day_label": label,
                        "default": "to_uppsala" if off else ("morning" if now.hour < 12 else "evening"),
                        "now_min": now.hour * 60 + now.minute, "updated": state["updated"]}
            body, ctype = json.dumps(data).encode(), "application/json"
        else:
            body, ctype = open("/app/web/index.html", "rb").read(), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    threading.Thread(target=poll, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8099), H).serve_forever()

import json, os, re, socket, ssl, struct, threading, time, urllib.error, urllib.request
from datetime import date, datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import urllib.parse
from xml.sax.saxutils import escape

TZ = ZoneInfo("Europe/Stockholm")
API = "https://api.trafikinfo.trafikverket.se/v2/data.json"
DATA = os.environ.get("DATA_DIR", "/data")
WEB = os.environ.get("WEB_DIR", "/app/web")
HIST = os.path.join(DATA, "history.json")
O = json.load(open(os.path.join(DATA, "options.json")))
KEY, FROM = O["api_key"], O["from_station"]
THRESH = int(O.get("delay_threshold_minutes", 2))
# Extra minutes a late train typically loses per remaining stop. Used until enough history has been learned.
GROWTH_DEFAULT = float(O.get("delay_growth_per_stop", 0.5) or 0)
HISTORY_DAYS = int(O.get("history_days", 30) or 0)  # days of Trafikverket history to learn from (0 = off)
MIN_SAMPLES = 4      # trips needed before a learned pattern is trusted
RANGE_SAMPLES = 6    # trips needed before a "usually X-Y min" range is shown
LOOKBACK_STOPS = 8   # how many stops before mine to learn from
MAX_TRIPS = int(O.get("learned_trips_max", 1000) or 1000)  # learned trips kept per trip type
HIST_LOCK = threading.RLock()


def opt(k, d=""):
    return (str(O.get(k) or d)).strip()


LANG = opt("language", "en") if opt("language", "en") in ("en", "sv") else "en"
STR = {
    "en": {"morning": "Morning", "evening": "Evening", "to": "to {x}", "to_tab": "To {x}", "all_day": "all day",
           "not_started": "Hasn’t departed yet", "before": "Further up the line, near {x}",
           "arrived": "Arrived at {x}", "at": "At {x}", "between": "Between {a} and {b}",
           "stops_before": "{n} stop{s} before {x}", "at_now": "At {x} now",
           "basis": "{d:+d} min at {x}, {n} stops away", "sensor": "{x} train",
           "basis_outlook": "{c}: trains here usually end up +{d} min ({n} trips)",
           "wx_snow": "Snow", "wx_leaves": "Leaves on the line", "wx_cold": "Hard frost", "wx_wind": "Strong wind",
           "wx_rain": "Heavy rain", "all_trains": "All trains",
           "usually": "usually {a}–{b} min", "right": "right {n} times out of 10",
           "basis_knock": "The {x} ahead is +{d} min; then this train is usually +{n} min",
           "a_cancel": "❌ {t} is cancelled", "a_cancel_m": "The {t} from {f} to {x} is cancelled.",
           "a_next": "Next train {t}.", "a_bus": "Bus {b}.", "a_delay": "⚠️ {t} delayed {n} min",
           "a_delay_m": "Expected from {f} at {e}.", "a_pred": "🔮 {t} likely ~{n} min late",
           "a_pred_m": "Trafikverket still says {v}. Likely departure ~{e}.", "a_ontime": "on time",
           "a_ok": "✅ {t} on time again", "a_ok_m": "Departs {f} at {e}.", "a_track": "🔀 {t} leaves from track {x}",
           "a_track_m": "Track changed{w}.", "a_was": ", was track {x}", "a_dis": "🚧 Disruption: {x}",
           "a_dis_m": "May affect your {t}.",
           "o_best": "Fastest: {w} {d}, arrives {a}.", "o_bus": "bus {x}", "o_train": "train {x}",
           "months": "January February March April May June July August September October November December"},
    "sv": {"morning": "Morgon", "evening": "Kväll", "to": "mot {x}", "to_tab": "Mot {x}", "all_day": "hela dagen",
           "not_started": "Har inte avgått än", "before": "Längre upp längs linjen, nära {x}",
           "arrived": "Framme i {x}", "at": "Vid {x}", "between": "Mellan {a} och {b}",
           "stops_before": "{n} {s} före {x}", "at_now": "Vid {x} nu",
           "basis": "{d:+d} min vid {x}, {n} stationer bort", "sensor": "Tåg {x}",
           "basis_outlook": "{c}: tågen här brukar bli +{d} min ({n} resor)",
           "wx_snow": "Snö", "wx_leaves": "Lövhalka", "wx_cold": "Sträng kyla", "wx_wind": "Hård vind",
           "wx_rain": "Kraftigt regn", "all_trains": "Alla tåg",
           "usually": "oftast {a}–{b} min", "right": "rätt {n} av 10 gånger",
           "basis_knock": "Tåget {x} före är +{d} min; då brukar det här bli +{n} min",
           "a_cancel": "❌ {t} är inställt", "a_cancel_m": "Tåget {t} från {f} mot {x} är inställt.",
           "a_next": "Nästa tåg {t}.", "a_bus": "Buss {b}.", "a_delay": "⚠️ {t} försenat {n} min",
           "a_delay_m": "Beräknad avgång från {f} {e}.", "a_pred": "🔮 {t} troligen ~{n} min sen",
           "a_pred_m": "Trafikverket säger fortfarande {v}. Troligen avgång ~{e}.", "a_ontime": "i tid",
           "a_ok": "✅ {t} går i tid igen", "a_ok_m": "Avgång från {f} {e}.", "a_track": "🔀 {t} går från spår {x}",
           "a_track_m": "Spårändrat{w}.", "a_was": ", var spår {x}", "a_dis": "🚧 Trafikstörning: {x}",
           "a_dis_m": "Kan påverka ditt tåg {t}.",
           "o_best": "Snabbast: {w} {d}, framme {a}.", "o_bus": "buss {x}", "o_train": "tåg {x}",
           "months": "januari februari mars april maj juni juli augusti september oktober november december"},
}
DAY_SV = {"New Year’s Day": "Nyårsdagen", "Epiphany": "Trettondedag jul", "Good Friday": "Långfredagen",
          "Easter Sunday": "Påskdagen", "Easter Monday": "Annandag påsk", "May Day": "Första maj",
          "Ascension Day": "Kristi himmelsfärdsdag", "Whit Sunday": "Pingstdagen", "National Day": "Nationaldagen",
          "Midsummer Eve": "Midsommarafton", "Midsummer Day": "Midsommardagen", "All Saints’ Day": "Alla helgons dag",
          "Christmas Eve": "Julafton", "Christmas Day": "Juldagen", "Boxing Day": "Annandag jul",
          "New Year’s Eve": "Nyårsafton", "Saturday": "Lördag", "Sunday": "Söndag"}


def T(key, **kw):
    """A text in the configured language."""
    if key == "stops_before":
        n = kw["n"]
        kw["s"] = ("s" if n != 1 else "") if LANG == "en" else ("stationer" if n != 1 else "station")
    return STR[LANG].get(key, STR["en"][key]).format(**kw)


def day_name(label):
    return DAY_SV.get(label, label) if LANG == "sv" and label else label


UP, GAV = opt("to_station", "Uppsala C"), opt("evening_to_station", "Gävle C")
OFF_S, OFF_E = opt("dayoff_start", "00:00"), opt("dayoff_end", "23:59")
WORK_TRIPS = [
    {"key": "morning", "label": T("morning"), "sub": T("to", x=UP), "from": FROM, "to": UP,
     "start": opt("window_start", "06:30"), "end": opt("window_end", "08:00"),
     "usual": opt("usual_departure"), "before": 7},
    {"key": "evening", "label": T("evening"), "sub": T("to", x=GAV), "from": FROM, "to": GAV,
     "start": opt("evening_start", "16:00"), "end": opt("evening_end", "21:00"),
     "usual": opt("evening_usual_departure"), "before": 3},
]


def short(station):
    """'Uppsala C' -> 'Uppsala', for tab names."""
    return station[:-2] if station.endswith(" C") else station


OFF_TRIPS = [
    {"key": "to_uppsala", "label": T("to_tab", x=short(UP)), "sub": T("all_day"), "from": FROM, "to": UP,
     "start": OFF_S, "end": OFF_E, "usual": "", "before": 7},
    {"key": "to_gavle", "label": T("to_tab", x=short(GAV)), "sub": T("all_day"), "from": FROM, "to": GAV,
     "start": OFF_S, "end": OFF_E, "usual": "", "before": 3},
]
TRIPS = WORK_TRIPS + OFF_TRIPS
sigs, lock = {}, threading.Lock()
state = {"trips": {t["key"]: {"trains": [], "route": None, "error": None, "disruptions": [], "nearby": [],
                              "weather": None, "report": [], "bus": None,
                              "accuracy": {"trips": 0}}
                   for t in TRIPS}, "updated": None}
SHOW_DISRUPTIONS = O.get("disruptions", True) is not False
MQTT_ON = O.get("mqtt", False) is True
WEATHER_ON = O.get("weather", True) is not False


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


class TrafikverketError(Exception):
    pass


def _tv_message(body):
    try:
        return json.loads(body)["RESPONSE"]["RESULT"][0]["ERROR"]["MESSAGE"]
    except Exception:
        return None


def query(xml):
    req = urllib.request.Request(API, data=xml.encode(), headers={"Content-Type": "text/xml; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            res = json.load(r)["RESPONSE"]["RESULT"][0]
    except urllib.error.HTTPError as e:
        # Trafikverket explains a refused query in the body; put that in the log instead of just "400 Bad Request".
        msg = _tv_message(e.read() or b"")
        raise TrafikverketError(f"HTTP {e.code}: {msg}" if msg else f"HTTP {e.code} {e.reason}") from None
    if "ERROR" in res:
        raise TrafikverketError(res["ERROR"].get("MESSAGE", "unknown error"))
    return res


def xa(v):
    """A value for an XML attribute in a Trafikverket query (names like "A & B", and nothing can break out)."""
    return escape(str(v), {'"': "&quot;"})


def sig(name):
    if name not in sigs:
        res = query(
            f'<REQUEST><LOGIN authenticationkey="{xa(KEY)}"/><QUERY objecttype="TrainStation" schemaversion="1.4">'
            f'<FILTER><EQ name="AdvertisedLocationName" value="{xa(name)}"/></FILTER>'
            f'</QUERY></REQUEST>')
        rows = res.get("TrainStation") or []
        if not rows:
            raise TrafikverketError(f"no station called '{name}' at Trafikverket, check the spelling (e.g. 'Uppsala C')")
        row = rows[0]
        sigs[name] = row["LocationSignature"]
        counties[row["LocationSignature"]] = row.get("CountyNo") or []
        if _point(row):
            coords[row["LocationSignature"]] = _point(row)
    return sigs[name]


names = {}
counties = {}   # station signature -> county numbers, used to look up traffic messages
coords = {}     # station signature -> (lat, lon), used for the weather forecast


def _point(row):
    """(lat, lon) from TrainStation's Geometry.WGS84, "POINT (lon lat)"."""
    m = re.search(r"POINT\s*\(\s*([-\d.]+)\s+([-\d.]+)", (row.get("Geometry") or {}).get("WGS84") or "")
    return (float(m.group(2)), float(m.group(1))) if m else None


def name_of(codes):
    miss = [c for c in set(codes) if c not in names]
    if miss:
        eqs = "".join(f'<EQ name="LocationSignature" value="{xa(c)}"/>' for c in miss)
        try:
            res = query(
                f'<REQUEST><LOGIN authenticationkey="{xa(KEY)}"/><QUERY objecttype="TrainStation" schemaversion="1.4">'
                f'<FILTER><OR>{eqs}</OR></FILTER></QUERY></REQUEST>')
            for r in res.get("TrainStation") or []:
                try:
                    names[r["LocationSignature"]] = str(r["AdvertisedLocationName"])
                    counties[r["LocationSignature"]] = r.get("CountyNo") or []
                except (KeyError, TypeError):
                    continue
        except Exception as e:
            print("name lookup failed:", e)
    return {c: names.get(c, c) for c in codes}


def t(s):
    return datetime.fromisoformat(s).astimezone(TZ) if s else None


def mins_between(a, b):
    return round((a - b).total_seconds() / 60)


def observed(stop):
    """(signed delay in minutes, actual time) from the latest actual report at a stop, or (None, None)."""
    for kind in ("Avgang", "Ankomst"):
        x = stop.get(kind)
        if x and x.get("TimeAtLocation"):
            act = t(x["TimeAtLocation"])
            return mins_between(act, t(x["AdvertisedTimeAtLocation"])), act
    return None, None


NO_BIKE = re.compile(r"\b(ingen|inga|ej|inte)\b[^.,;]{0,20}\bcyk(el|l)|\bcyk(el|l)\w*\b[^.,;]{0,20}\b(ej|inte|ingen)\b"
                     r"|\bno bikes?\b|\bbikes? not\b", re.I)


def bike_note(x):
    """Trafikverket's text if this train doesn't take bikes (e.g. "Ingen cykel"), else None."""
    for d in (x.get("OtherInformation") or []) + (x.get("Deviation") or []):
        text = str(d.get("Description") or "") if isinstance(d, dict) else ""
        if NO_BIKE.search(text):
            return text.strip()
    return None


def fetch(day, tr, lead=0):
    """Departures in the trip's window (and `lead` minutes before it, marked "early", to know the train ahead)."""
    a = (datetime.combine(day, hm(tr["start"]), TZ) - timedelta(minutes=lead)).isoformat()
    b = datetime.combine(day, hm(tr["end"]), TZ).isoformat()
    frm, to = sig(tr["from"]), sig(tr["to"])
    fields = "".join(f"<INCLUDE>{f}</INCLUDE>" for f in (
        "AdvertisedTrainIdent AdvertisedTimeAtLocation EstimatedTimeAtLocation TimeAtLocation Canceled "
        "Deviation OtherInformation ProductInformation ToLocation ViaToLocation TrackAtLocation").split())
    res = query(
        f'<REQUEST><LOGIN authenticationkey="{xa(KEY)}"/><QUERY objecttype="TrainAnnouncement" schemaversion="1.9" '
        f'orderby="AdvertisedTimeAtLocation"><FILTER><AND><EQ name="ActivityType" value="Avgang"/>'
        f'<EQ name="LocationSignature" value="{xa(frm)}"/><EQ name="Advertised" value="true"/>'
        f'<GTE name="AdvertisedTimeAtLocation" value="{a}"/><LTE name="AdvertisedTimeAtLocation" value="{b}"/>'
        f'</AND></FILTER>{fields}</QUERY></REQUEST>')
    out, seen, bad = [], set(), 0
    for x in res.get("TrainAnnouncement") or []:
        try:
            dest = [l["LocationName"] for l in (x.get("ToLocation") or []) + (x.get("ViaToLocation") or [])]
            ident = str(x["AdvertisedTrainIdent"])
            if to not in dest or ident in seen:
                continue
            adv, est, act = t(x["AdvertisedTimeAtLocation"]), t(x.get("EstimatedTimeAtLocation")), t(x.get("TimeAtLocation"))
            real = act or est or adv
            delay = max(0, round((real - adv).total_seconds() / 60))
            status = "cancelled" if x.get("Canceled") is True else ("delayed" if delay >= THRESH else "on_time")
            track = x.get("TrackAtLocation")
            item = {
                "id": ident, "planned": adv.strftime("%H:%M"), "expected": real.strftime("%H:%M"),
                "minutes": int((adv.hour * 60 + adv.minute)), "delay": delay, "status": status,
                "departed": bool(act), "track": str(track) if isinstance(track, (str, int)) else None,
                "product": str(((x.get("ProductInformation") or [{}])[0] or {}).get("Description") or "Train"),
                "to": str(((x.get("ToLocation") or [{}])[-1] or {}).get("LocationName") or ""),
                "note": ", ".join(str(d.get("Description") or "") for d in (x.get("Deviation") or [])
                                  if isinstance(d, dict)),
                "bike": bike_note(x),
            }
            item["no_bike"] = item["bike"] is not None
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError):
            bad += 1
            continue
        seen.add(ident)
        out.append(item)
    if bad:
        print(f"{tr['key']}: skipped {bad} train(s) with unexpected data from Trafikverket")
    nm = name_of([x["to"] for x in out])
    for x in out:
        x["to"] = nm.get(x["to"], x["to"])
    return out


def route_raw(ident, day):
    """(order, stops) for one train on one day: stations in timetable order and {sig: {ActivityType: announcement}}."""
    a = datetime.combine(day, dtime(0, 0), TZ)
    b = a + timedelta(days=1, hours=4)
    fields = "".join(f"<INCLUDE>{f}</INCLUDE>" for f in (
        "LocationSignature ActivityType AdvertisedTimeAtLocation EstimatedTimeAtLocation TimeAtLocation").split())
    res = query(
        f'<REQUEST><LOGIN authenticationkey="{xa(KEY)}"/><QUERY objecttype="TrainAnnouncement" schemaversion="1.9" '
        f'orderby="AdvertisedTimeAtLocation"><FILTER><AND><EQ name="AdvertisedTrainIdent" value="{xa(ident)}"/>'
        f'<EQ name="Advertised" value="true"/><GTE name="AdvertisedTimeAtLocation" value="{a.isoformat()}"/>'
        f'<LTE name="AdvertisedTimeAtLocation" value="{b.isoformat()}"/></AND></FILTER>{fields}</QUERY></REQUEST>')
    stops, order = {}, []
    for x in res.get("TrainAnnouncement") or []:
        try:
            loc, act = x["LocationSignature"], x["ActivityType"]
            t(x["AdvertisedTimeAtLocation"]), t(x.get("EstimatedTimeAtLocation")), t(x.get("TimeAtLocation"))
            if not isinstance(loc, str) or act not in ("Avgang", "Ankomst"):
                continue
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            continue
        if loc not in stops:
            stops[loc] = {}
            order.append(loc)
        stops[loc][act] = x
    return order, stops


def trip_record(order, stops, frm, ident, day):
    """What happened on a finished trip: final delay at my station and the delay seen at each stop before it."""
    if frm not in order:
        return None
    fs = stops[frm]
    if not (fs.get("Avgang") or {}).get("TimeAtLocation"):
        return None
    final, _ = observed(fs)
    i = order.index(frm)
    up = {}
    for j in range(max(0, i - LOOKBACK_STOPS), i):
        o, _ = observed(stops[order[j]])
        if o is not None:
            up[order[j]] = [o, i - j]
    if not up:
        return None
    rec = {"id": str(ident), "date": day.isoformat(), "final": final, "up": up}
    wx = weather_at(t((fs.get("Avgang") or fs.get("Ankomst"))["AdvertisedTimeAtLocation"]))
    if wx is not None:
        rec["wx"] = wx
    return rec


def median(v):
    s = sorted(v)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def quantile(v, q):
    s = sorted(v)
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def predict(key, ident, station, obs, n, recs=None, flags=()):
    """Predicted delay (minutes) at my station, given delay `obs` seen at `station`, `n` stops before it.

    In order of preference:
      weather     trips past this station in today's conditions (snow, leaves on the line...), once there are enough
      same_train  this train number's own history past this station (it runs the same timetable every day)
      station     every learned trip past this station
      per_stop    average growth per stop over all late trips, times the stops left
      default     delay_growth_per_stop from the settings, times the stops left
    A train that is on time upstream is predicted from what on-time trains usually end up as at my station."""
    recs = trips_learned(key) if recs is None else recs
    late = obs >= 1
    base = max(0, obs)

    def outcomes(rs):
        out = []
        for r in rs:
            u = r["up"].get(station)
            if not u or (u[0] >= 1) != late:
                continue
            fin = max(0, r["final"])
            out.append(base + fin - max(0, u[0]) if late else fin)
        return out

    tries = [("weather", outcomes([r for r in recs if fl in (r.get("wx") or [])]), fl) for fl in flags]
    tries += [("same_train", outcomes([r for r in recs if r["id"] == str(ident)]), None),
              ("station", outcomes(recs), None)]
    for method, vals, fl in tries:
        if len(vals) >= MIN_SAMPLES:
            rng = None
            if len(vals) >= RANGE_SAMPLES:
                rng = [max(0, round(quantile(vals, .25))), max(0, round(quantile(vals, .75)))]
            out = {"delay": max(0, round(median(vals))), "method": method, "samples": len(vals),
                   "range": rng, "per_stop": None}
            if fl:
                out["condition"] = fl
            return out
    if not late:
        return {"delay": 0, "method": "on_time", "samples": 0, "range": None, "per_stop": None}
    rates = []
    for r in recs:
        rr = [(max(0, r["final"]) - u[0]) / u[1] for u in r["up"].values() if u[0] >= 1 and u[1] > 0]
        if rr:
            rates.append(sum(rr) / len(rr))
    if len(rates) >= MIN_SAMPLES:
        # growth per stop, also negative: trains that usually catch up are predicted to catch up
        g, method, cnt = min(3.0, max(-1.0, median(rates))), "per_stop", len(rates)
    else:
        g, method, cnt = GROWTH_DEFAULT, "default", 0
    return {"delay": max(0, round(base + g * n)), "method": method, "samples": cnt, "range": None,
            "per_stop": round(g, 1)}


def route_for(ident, day, tr):
    order, stops = route_raw(ident, day)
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
        obs, _ = observed(stops[loc])
        items.append({"name": nm[loc], "sig": loc, "time": shown.strftime("%H:%M"), "state": state_,
                      "late": max(0, mins_between(shown, planned)),
                      "obs": obs, "planned": planned.strftime("%H:%M"), "pred": None,
                      "mine": loc == frm, "dest": loc == to, "done_after": False})
    for i in range(len(items) - 1):
        items[i]["done_after"] = items[i + 1]["state"] != "upcoming"
    sub = None
    if last_all < 0:
        pos = {"kind": "not_started", "index": -1, "label": T("not_started")}
    elif last_all < first:
        pos = {"kind": "before", "index": -1, "label": T("before", x=nm[order[last_all]])}
    elif last_all > i_to:
        pos = {"kind": "arrived", "index": len(items) - 1, "label": T("arrived", x=items[-1]['name'])}
    else:
        j = last_all - first
        if items[j]["state"] == "current":
            pos = {"kind": "at", "index": j, "label": T("at", x=items[j]['name'])}
        elif j == len(items) - 1:
            pos = {"kind": "arrived", "index": j, "label": T("arrived", x=items[j]['name'])}
        else:
            pos = {"kind": "between", "index": j, "label": T("between", a=items[j]['name'], b=items[j + 1]['name'])}
    away = i_from - last_all
    if last_all >= 0 and away > 0:
        sub = T("stops_before", n=away, x=tr['from'])
    elif last_all >= 0 and last_all == i_from and pos["kind"] == "at":
        sub = T("at_now", x=tr['from'])
    pos["sub"] = sub

    # Prediction: carry the latest delay seen before my station forward, using what history says happens next
    prediction = None
    fs = stops[frm]
    frm_planned = t((fs.get("Avgang") or fs.get("Ankomst"))["AdvertisedTimeAtLocation"])
    left_mine = bool((fs.get("Avgang") or {}).get("TimeAtLocation"))
    if 0 <= last_all < i_from and not left_mine:
        st = order[last_all]
        obs, _ = observed(stops[st])
        if obs is not None:
            n = i_from - last_all
            p = predict(tr["key"], ident, st, obs, n, flags=(conditions(frm_planned) or {}).get("flags") or ())
            prediction = {"station": name_of([st])[st], "observed": obs, "stops_left": n, **p,
                          "expected": (frm_planned + timedelta(minutes=p["delay"])).strftime("%H:%M")}
            for it in items:
                if it["mine"]:
                    it["pred"] = prediction["expected"]

    # Learning: once the train has left my station, remember how the trip went
    if left_mine:
        rec = trip_record(order, stops, frm, ident, day)
        if rec:
            save_trip(tr["key"], rec)

    return {"id": ident, "stops": items, "position": pos, "prediction": prediction}


def save_hist(h):
    tmp = HIST + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(h, fh)
        fh.flush()
        os.fsync(fh.fileno())        # a power cut must never leave a half-written history behind
    os.replace(tmp, HIST)


def save_trip(key, rec):
    """Store a learned trip. Returns False if it was already known."""
    with HIST_LOCK:
        h = load_hist()
        g = h.setdefault("_trips", {}).setdefault(key, {})
        sid = f"{rec['date']}:{rec['id']}"
        if sid in g:
            return False
        g[sid] = rec
        for k in sorted(g)[:-MAX_TRIPS]:
            del g[k]
        save_hist(h)
        return True


def trips_learned(key):
    return list(read_hist().get("_trips", {}).get(key, {}).values())


def backfill(today, days=None, pause=0.5):
    """Learn from Trafikverket's history: replay the last `days` days of my trips. Each day is only fetched once."""
    days = HISTORY_DAYS if days is None else days
    stats = {"days": 0, "empty": 0, "trips": 0, "errors": 0}
    for back in range(1, days + 1):
        d = today - timedelta(days=back)
        for tr in trips_for(d):
            dk = f"{tr['key']}:{d.isoformat()}"
            if dk in read_hist().get("_backfilled", {}):
                continue
            try:
                trains = fetch(d, tr)
                frm = sig(tr["from"])
                for x in trains:
                    if x["status"] == "cancelled":
                        continue
                    order, stops = route_raw(x["id"], d)
                    rec = trip_record(order, stops, frm, x["id"], d)
                    if rec and save_trip(tr["key"], rec):
                        stats["trips"] += 1
                    if pause:
                        time.sleep(pause)
                stats["days" if trains else "empty"] += 1
                with HIST_LOCK:
                    h = load_hist()
                    b = h.setdefault("_backfilled", {})
                    b[dk] = len(trains)
                    for k in sorted(b, key=lambda k: k.split(":")[-1])[:-1000]:
                        del b[k]
                    save_hist(h)
            except Exception as e:
                stats["errors"] += 1
                print("backfill", dk, "failed:", e)
    print("backfill:", stats)
    return stats


# ---------------------------------------------------------------- weather (SMHI open data)

SMHI = ("https://opendata-download-metfcst.smhi.se/api/category/snow1g/version/1/geotype/point/"
        "lon/{lon}/lat/{lat}/data.json")
LEAF_WEEKS = (36, 46)      # Trafikverket's leaf-slip season (spårhalka), ISO weeks
WX_FLAGS = ("snow", "leaves", "cold", "wind", "rain")
# SMHI symbol_code: 12-14 sleet showers, 15-17 snow showers, 22-24 sleet, 25-27 snowfall
SNOW_SYMBOLS = {12, 13, 14, 15, 16, 17, 22, 23, 24, 25, 26, 27}
WX_KEEP_DAYS = 45
_wx = {"key": None, "at": 0.0, "rows": [], "error": None}


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "morning-train-home-assistant-app"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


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


def weather_effect(recs, flags):
    """What history says about today's conditions: for each flag, the trips that ran in it compared with trips in
    calm weather. Returns the strongest learned effect, or the one closest to being learned."""
    known = [r for r in recs if "wx" in r]
    calm = [max(0, r["final"]) for r in known if not set(r["wx"]) & set(WX_FLAGS)]
    best = None
    for fl in flags:
        bad = [max(0, r["final"]) for r in known if fl in r["wx"]]
        e = {"condition": fl, "samples": len(bad), "needed": MIN_SAMPLES, "extra": None, "typical": None, "range": None}
        if len(bad) >= MIN_SAMPLES and len(calm) >= MIN_SAMPLES:
            e["extra"] = max(0, round(sum(bad) / len(bad) - sum(calm) / len(calm)))
            e["typical"] = max(0, round(median(bad)))
            if len(bad) >= RANGE_SAMPLES:
                e["range"] = [max(0, round(quantile(bad, .25))), max(0, round(quantile(bad, .75)))]
        rank = (e["extra"] is not None, e["extra"] or 0, e["samples"])
        if best is None or rank > best[0]:
            best = (rank, e)
    return best and best[1]


def outlook(key, f, day):
    """Before the train is under way: today's weather for my departure and what it usually means."""
    wx = conditions(datetime.combine(day, hm(f["planned"]), TZ))
    if not wx:
        return None, None
    eff = weather_effect(trips_learned(key), wx["flags"]) if wx["flags"] else None
    wx["effect"] = eff
    p = None
    if eff and eff["extra"] and eff["typical"] is not None and eff["typical"] > f["delay"]:
        planned = datetime.combine(day, hm(f["planned"]), TZ)
        p = {"delay": eff["typical"], "method": "outlook", "condition": eff["condition"], "samples": eff["samples"],
             "range": eff["range"], "per_stop": None, "station": None, "observed": None, "stops_left": None,
             "expected": (planned + timedelta(minutes=eff["typical"])).strftime("%H:%M")}
    return wx, p


# ---------------------------------------------------------------- knock-on from the train ahead

AHEAD_GAP = 60      # minutes: a train further ahead than this doesn't count


def mark_ahead(trains, early=()):
    """Give every train the one that leaves your station before it (same direction), if it's within an hour."""
    pool = sorted([x for x in list(early) + list(trains) if x["status"] != "cancelled"], key=lambda x: x["minutes"])
    for x in trains:
        prev = [y for y in pool if y["minutes"] < x["minutes"]]
        y = prev[-1] if prev else None
        x["ahead"] = ({"id": y["id"], "planned": y["planned"], "delay": y["delay"], "departed": y["departed"],
                       "gap": x["minutes"] - y["minutes"]}
                      if y and x["minutes"] - y["minutes"] <= AHEAD_GAP else None)


def ahead_pairs(key, today):
    """(delay of the train ahead, delay of this train) for finished days, from the saved day-by-day history."""
    out = []
    for d, trains in read_hist().get(key, {}).items():
        if d >= today.isoformat():
            continue
        rows = sorted(trains.values(), key=lambda x: x["planned"])
        for i, x in enumerate(rows):
            if x["status"] == "cancelled":
                continue
            a = x.get("ahead")
            if isinstance(a, list) and len(a) == 2 and _num(a[0]):
                out.append((a[0], x["delay"]))
                continue
            prev = [y for y in rows[:i] if y["status"] != "cancelled"]      # days saved before 1.9.0
            if prev:
                y = prev[-1]
                gap = (hm(x["planned"]).hour * 60 + hm(x["planned"]).minute) - (hm(y["planned"]).hour * 60 + hm(y["planned"]).minute)
                if 0 < gap <= AHEAD_GAP:
                    out.append((y["delay"], x["delay"]))
    return out


def knock_on(key, ahead_delay, today):
    """What happened to trains whose train ahead was about this late: how many were late too, and by how much."""
    if ahead_delay < THRESH:
        return None
    floor = max(THRESH, ahead_delay // 2)
    mine = [own for a, own in ahead_pairs(key, today) if a >= floor]
    out = {"samples": len(mine), "needed": MIN_SAMPLES, "late": sum(o >= THRESH for o in mine),
           "typical": None, "range": None}
    if len(mine) >= MIN_SAMPLES:
        out["typical"] = max(0, round(median(mine)))
        if len(mine) >= RANGE_SAMPLES:
            out["range"] = [max(0, round(quantile(mine, .25))), max(0, round(quantile(mine, .75)))]
    return out


def knock_on_prediction(key, f, day, p):
    """If the train ahead is late now and history says yours then usually is too, an early estimate from that."""
    a = f.get("ahead")
    if not a or f["departed"] or f["status"] == "cancelled" or a["delay"] < THRESH:
        return p, None
    k = knock_on(key, a["delay"], day)
    info = k and {**k, "ahead": a["planned"], "ahead_delay": a["delay"]}
    if k and k["typical"] is not None and k["typical"] >= THRESH and k["typical"] > f["delay"] \
            and (not p or k["typical"] > p["delay"]):
        planned = datetime.combine(day, hm(f["planned"]), TZ)
        p = {"delay": k["typical"], "method": "knock_on", "samples": k["samples"], "range": k["range"],
             "per_stop": None, "station": None, "observed": None, "stops_left": None,
             "expected": (planned + timedelta(minutes=k["typical"])).strftime("%H:%M"),
             "ahead": a["planned"], "ahead_delay": a["delay"], "late": k["late"]}
    return p, info


# ---------------------------------------------------------------- confidence

def confidence(key, method, today):
    """How often estimates were right (within 2 minutes) over the last 30 days: for this kind of estimate if there
    are 5 or more, otherwise for all of them."""
    cut = (today - timedelta(days=ACC_DAYS)).isoformat()
    rows = []
    for v in read_hist().get("_accuracy", {}).get(key, {}).values():
        if v["date"] < cut:
            continue
        hz = v.get("h") or {}
        rows += [{**e, "final": v["final"]} for e in hz.values()] if hz else [v]
    same = [r for r in rows if r.get("method") == method]
    use, scope = (same, "method") if len(same) >= 5 else (rows, "all") if len(rows) >= 5 else (None, None)
    if not use:
        return None
    ok = sum(abs(r["pred"] - r["final"]) <= 2 for r in use)
    return {"right": round(10 * ok / len(use)), "of": 10, "percent": round(100 * ok / len(use)),
            "trips": len(use), "scope": scope}


def confidence_text(p):
    if not p:
        return None
    bits = []
    if p.get("range") and p["range"][0] != p["range"][1]:
        bits.append(T("usually", a=p["range"][0], b=p["range"][1]))
    c = p.get("confidence")
    if c:
        bits.append(T("right", n=c["right"]))
    return ", ".join(bits) or None


# ---------------------------------------------------------------- monthly report

def _fold(months, day, trains):
    m = months.setdefault(day[:7], {})
    for x in trains.values():
        r = m.setdefault(x["planned"], {"n": 0, "on_time": 0, "delayed": 0, "cancelled": 0, "delay_sum": 0, "max": 0})
        r["n"] += 1
        r[x["status"]] = r.get(x["status"], 0) + 1
        if x["status"] != "cancelled":
            r["delay_sum"] += x["delay"]
            r["max"] = max(r["max"], x["delay"])


def _stats(rows):
    tot = {"n": 0, "on_time": 0, "delayed": 0, "cancelled": 0, "delay_sum": 0, "max": 0}
    for r in rows:
        for k in tot:
            tot[k] = max(tot[k], r.get(k, 0)) if k == "max" else tot[k] + r.get(k, 0)
    n, ran = tot["n"], tot["n"] - tot["cancelled"]
    return {"trips": n, "on_time_pct": round(100 * tot["on_time"] / n) if n else None,
            "avg_delay": round(tot["delay_sum"] / ran, 1) if ran else None,
            "cancelled": tot["cancelled"], "max_delay": tot["max"]}


def month_label(m):
    return f'{T("months").split()[int(m[5:]) - 1].capitalize()} {m[:4]}'


def monthly_report(key, usual, today, months=6):
    """Punctuality per month for finished days: your usual departures one by one, and all of them together."""
    h = read_hist()
    per = json.loads(json.dumps(h.get("_months", {}).get(key, {})))
    for d, trains in h.get(key, {}).items():
        if d < today.isoformat():
            _fold(per, d, trains)
    out = []
    for m in sorted(per, reverse=True)[:months]:
        rows = per[m]
        picks = usual_match(usual, rows, exact_first=False)
        mine = {p: r for p, r in rows.items() if p in picks}
        out.append({"month": m, "label": month_label(m),
                    "all": _stats(list((mine or rows).values())),
                    "scope": "usual" if mine else "all",
                    "departures": [{"planned": p, **_stats([r])} for p, r in sorted(mine.items())]})
    return out


# ---------------------------------------------------------------- buses (UL via Trafiklab Realtime APIs)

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
        msg = str(e) if isinstance(e, TrafikverketError) else type(e).__name__ + ": " + str(e)
        if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403):
            msg = "Trafiklab didn't accept the key, check trafiklab_key"
        elif isinstance(e, urllib.error.HTTPError) and e.code == 429:
            msg = "Trafiklab's call limit for the key is reached"
        if msg != _bus["error"]:
            print(tr["key"], "bus times failed:", msg)
        _bus["error"] = msg
        card["error"] = msg
    return card


# ---------------------------------------------------------------- other ways to get there (trains and buses)

WALK_STATION = max(0, min(60, int(O.get("walk_to_station_minutes") or 0)))
WALK_BUS = max(0, min(60, int(O.get("walk_to_bus_minutes") or 0)))
_arr_cache = {}          # (trip key, day) -> (at, {ident: (planned, expected, cancelled)})
_opt_cache = {}          # (trip key, day) -> (at, card): what the page asked for on a normal day


def train_arrivals(tr, day, a, b):
    """When trains leaving my station between a and b arrive at the destination: {ident: (planned, expected,
    cancelled)} as "HH:MM". One query per trip, cached a minute."""
    k = (tr["key"], day.isoformat())
    hit = _arr_cache.get(k)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    lo, hi = a.isoformat(), (b + timedelta(hours=3)).isoformat()
    fields = "".join(f"<INCLUDE>{f}</INCLUDE>" for f in
                     "AdvertisedTrainIdent AdvertisedTimeAtLocation EstimatedTimeAtLocation TimeAtLocation Canceled".split())
    res = query(
        f'<REQUEST><LOGIN authenticationkey="{xa(KEY)}"/><QUERY objecttype="TrainAnnouncement" schemaversion="1.9" '
        f'orderby="AdvertisedTimeAtLocation"><FILTER><AND><EQ name="ActivityType" value="Ankomst"/>'
        f'<EQ name="LocationSignature" value="{xa(sig(tr["to"]))}"/><EQ name="Advertised" value="true"/>'
        f'<GTE name="AdvertisedTimeAtLocation" value="{lo}"/><LTE name="AdvertisedTimeAtLocation" value="{hi}"/>'
        f'</AND></FILTER>{fields}</QUERY></REQUEST>')
    out = {}
    for x in res.get("TrainAnnouncement") or []:
        try:
            adv = t(x["AdvertisedTimeAtLocation"])
            real = t(x.get("TimeAtLocation")) or t(x.get("EstimatedTimeAtLocation")) or adv
            out.setdefault(str(x["AdvertisedTrainIdent"]),
                           (adv.strftime("%H:%M"), real.strftime("%H:%M"), x.get("Canceled") is True))
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            continue
    if len(_arr_cache) > 20:
        _arr_cache.clear()
    _arr_cache[k] = (time.time(), out)
    return out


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


def _hm_dt(day, s):
    return datetime.combine(day, hm(s), TZ) if s else None


def _near(ref, s):
    """The "HH:MM" closest to `ref`: 00:15 seen from 23:50 is after midnight, not almost a day earlier."""
    if not s:
        return None
    return min((_hm_dt(ref.date() + timedelta(days=d), s) for d in (-1, 0, 1)), key=lambda x: abs(x - ref))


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
            bus_err = str(e) if isinstance(e, TrafikverketError) else type(e).__name__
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


# ---------------------------------------------------------------- traffic messages (disruptions)

_msg_cache = {"key": None, "at": 0.0, "rows": []}


def train_messages(county_list):
    """Trafikverket's ongoing rail events (OperativeEvent, which replaced TrainMessage in 2025) for these counties,
    cached for two minutes."""
    key = tuple(sorted(county_list))
    if _msg_cache["key"] == key and time.time() - _msg_cache["at"] < 120:
        return _msg_cache["rows"]
    eqs = "".join(f'<EQ name="CountyNo" value="{xa(c)}"/>' for c in key)
    county = eqs if len(key) == 1 else f"<OR>{eqs}</OR>"
    res = query(f'<REQUEST><LOGIN authenticationkey="{xa(KEY)}"/><QUERY namespace="ols.open" objecttype="OperativeEvent" '
                f'schemaversion="1.0" orderby="ModifiedDateTime desc" limit="100"><FILTER><AND>{county}'
                f'<EQ name="EventState" value="1"/></AND></FILTER></QUERY></REQUEST>')
    rows = res.get("OperativeEvent", [])
    _msg_cache.update(key=key, at=time.time(), rows=rows)
    return rows


def _clock(dt, now):
    if not dt:
        return None
    return dt.strftime("%H:%M") if dt.date() == now.date() else dt.strftime("%d/%m %H:%M")


def _latest(times):
    times = [x for x in times if x]
    return max(times) if times else None


ENDED_GRACE = timedelta(minutes=30)


def _event_ended(ev, impacts, now):
    """Trafikverket keeps some events ongoing long after they ended. A published end time decides; otherwise an event
    whose expected end passed more than 30 minutes ago without any later update counts as over. (A fault that runs
    late gets an updated forecast, which keeps it showing; a stale warning on a normal morning is worse.)"""
    end = t(ev.get("EndDateTime"))
    if end:
        return end <= now
    ends = [t(i.get("EndDateTime")) for i in impacts]
    if not impacts or None in ends:
        return False
    expected = max(ends)
    updated = _latest([t(ev.get("ModifiedDateTime"))] + [t((i.get("PublicMessage") or {}).get("ModifiedDateTime"))
                                                         for i in impacts])
    return expected + ENDED_GRACE < now and (updated is None or updated < expected)


def disruptions_for(station_sigs, now, until=None):
    """Ongoing rail events that affect any of these stations, newest first (at most three).
    With `until`, events that start later but before then are included too."""
    station_sigs = {x for x in station_sigs if x}
    cs = sorted({c for sg in station_sigs for c in counties.get(sg, [])})
    if not SHOW_DISRUPTIONS or not cs:
        return []
    out = []
    for ev in train_messages(cs):
        impacts = ev.get("TrafficImpact") or []
        if ev.get("Deleted") or ev.get("EventState", 1) != 1 or _event_ended(ev, impacts, now):
            continue
        start = t(ev.get("StartDateTime"))
        if start and start > max(now, until or now):
            continue
        current = [i for i in impacts if not (t(i.get("EndDateTime")) and t(i.get("EndDateTime")) <= now)] or impacts
        hit = {loc.get("Signature") for i in current for sec in (i.get("SelectedSection") or [])
               for loc in (sec.get("SectionLocation") or []) if loc.get("Affected")}
        for sec in ev.get("EventSection") or []:
            hit |= {(sec.get(k) or {}).get("Signature") for k in ("FromLocation", "ToLocation", "ViaLocation")}
        if not hit & station_sigs:
            continue
        # An event can carry several public messages over time; the newest one with text is the current one.
        msgs = [i["PublicMessage"] for i in impacts if i.get("PublicMessage")]
        msgs = [m for m in msgs if (m.get("Header") or "").strip() or (m.get("Description") or "").strip()] or msgs
        msg = max(msgs, key=lambda m: m.get("ModifiedDateTime") or "") if msgs else {}
        upd = t(msg.get("ModifiedDateTime")) or t(ev.get("ModifiedDateTime")) or start
        header = (msg.get("Header") or "").strip() or (ev.get("EventType") or {}).get("Description") or ""
        ends = [t(i.get("EndDateTime")) for i in impacts]
        end = t(ev.get("EndDateTime")) or (None if not ends or None in ends else max(ends))
        out.append({"id": ev.get("OperativeEventId"), "header": header,
                    "description": (msg.get("Description") or "").strip(),
                    "start": _clock(start, now),
                    "expected_end": _clock(_latest(ends), now),
                    "updated": _clock(upd, now), "_sort": upd.isoformat() if upd else "",
                    "_from": start.isoformat() if start else None, "_to": end.isoformat() if end else None})
    out.sort(key=lambda d: d["_sort"], reverse=True)
    for d in out:
        d.pop("_sort")
    return out[:3]


def _public(d):
    return {k: v for k, v in d.items() if not k.startswith("_")}


def split_disruptions(dis, tr, trains, now):
    """(relevant, nearby). An event is relevant when it is active during the rest of today's travel window AND your
    own trains are actually hit (late, likely late or cancelled). Trafikverket marks whole lines as affected, so an
    event on the line that isn't touching your trains is only shown as nearby traffic info."""
    ws = datetime.combine(now.date(), hm(tr["start"]), TZ)
    we = datetime.combine(now.date(), hm(tr["end"]), TZ)
    lo = max(now, ws)

    def current(x):   # trains still ahead, or that left in the last half hour
        planned = datetime.combine(now.date(), hm(x["planned"]), TZ)
        return not x["departed"] or now - planned <= timedelta(minutes=30)

    def hurt(x):    # a weather-only warning says nothing about this event, so it doesn't count
        live_late = x.get("likely_late") and (x.get("prediction") or {}).get("method") != "outlook"
        return x["status"] in ("delayed", "cancelled") or live_late

    hit = any(hurt(x) for x in trains if current(x))
    rel, near = [], []
    for d in dis:
        a, b = t(d.get("_from")), t(d.get("_to"))
        in_window = now <= we and (a is None or a <= we) and (b is None or b >= lo)
        (rel if in_window and hit else near).append(_public(d))
    return rel, near


# ---------------------------------------------------------------- track changes

first_track = {}   # "date:train" -> the first track announced today


def mark_tracks(day, trains):
    """Flag trains whose departure track changed since the app first saw it (or that Trafikverket marks as changed)."""
    today = day.isoformat()
    for k in [k for k in first_track if not k.startswith(today)]:
        del first_track[k]
    for x in trains:
        k, track = f"{today}:{x['id']}", x.get("track")
        if track and k not in first_track:
            first_track[k] = track
        prev = first_track.get(k)
        moved = bool(track and prev and track != prev)
        x["track_changed"] = moved or "spårändr" in (x.get("note") or "").lower()
        x["previous_track"] = prev if moved else None


# ---------------------------------------------------------------- prediction accuracy

ACC_DAYS = 30


HORIZONS = ("early", "far", "mid", "near")    # before it starts, 5+ stops away, 3-4 stops, 2 stops


def horizon(p):
    if p["method"] in ("outlook", "knock_on") or p.get("stops_left") is None:
        return "early"
    s = p["stops_left"]
    return "far" if s >= 5 else "mid" if s >= 3 else "near"


def note_prediction(key, day, x, p):
    """Remember a train's estimates next to what Trafikverket said at the same moment: the FIRST estimate made in
    each distance band (before it starts, 5+, 3-4 and 2 stops away), so an early guess that later changed is still
    scored, plus the latest one 2+ stops away (pred/tv, as before)."""
    k = f"{day.isoformat()}:{x['id']}"
    with HIST_LOCK:
        h = load_hist()
        g = h.setdefault("_pending", {}).setdefault(key, {})
        old = g.get(k) or {}
        hz = dict(old.get("h") or {})
        hz.setdefault(horizon(p), {"pred": p["delay"], "tv": x["delay"], "method": p["method"]})
        new = {"date": day.isoformat(), "id": str(x["id"]), "pred": p["delay"], "tv": x["delay"],
               "method": p["method"], "stops": p["stops_left"], "h": hz}
        if old == new:
            return
        g[k] = new
        cut = (day - timedelta(days=2)).isoformat()
        for kk in [kk for kk, v in g.items() if v["date"] < cut]:
            del g[kk]
        save_hist(h)


def settle_predictions(key, day, trains):
    """When a train with a remembered estimate has left, store how the estimate turned out."""
    g = read_hist().get("_pending", {}).get(key, {})
    done = [(f"{day.isoformat()}:{x['id']}", x) for x in trains
            if x["departed"] and x["status"] != "cancelled" and f"{day.isoformat()}:{x['id']}" in g]
    if not done:
        return
    with HIST_LOCK:
        h = load_hist()
        g = h.setdefault("_pending", {}).setdefault(key, {})
        a = h.setdefault("_accuracy", {}).setdefault(key, {})
        for k, x in done:
            v = g.pop(k, None)
            if v:
                a[k] = {**v, "final": x["delay"]}
        for kk in sorted(a)[:-500]:
            del a[kk]
        save_hist(h)


def _first(r):
    """A trip's earliest estimate (the first one made, in the earliest distance band it had)."""
    hz = r.get("h") or {}
    b = next((b for b in HORIZONS if b in hz), None)
    return (b, hz[b]) if b else ("near", r)


def accuracy(key, today):
    """How often the app's estimate, and Trafikverket's own estimate at the same moment, were within 2 minutes of
    how late the train really left. The headline uses each trip's FIRST estimate (not one that was refined as the
    train came closer); `horizons` splits it by distance; `push` is how often a "likely late" push was right."""
    cut = (today - timedelta(days=ACC_DAYS)).isoformat()
    hist = read_hist()
    rows = [v for v in hist.get("_accuracy", {}).get(key, {}).values() if v["date"] >= cut]
    pushes = [v for v in hist.get("_push_score", {}).get(key, {}).values() if v["date"] >= cut]
    push = {"sent": len(pushes), "right": sum(v["final"] >= THRESH for v in pushes),
            "close": sum(abs(v["final"] - v["minutes"]) <= 2 for v in pushes)}
    push["percent"] = round(100 * push["right"] / len(pushes)) if pushes else None
    if not rows:
        return {"trips": 0, "days": ACC_DAYS, "horizons": [], "push": push}

    def score(pairs):
        n = len(pairs)
        app = [abs(e["pred"] - fin) for e, fin in pairs]
        tv = [abs(e["tv"] - fin) for e, fin in pairs]
        return {"trips": n, "app_within_2": round(100 * sum(x <= 2 for x in app) / n),
                "tv_within_2": round(100 * sum(x <= 2 for x in tv) / n),
                "app_avg_error": round(sum(app) / n, 1), "tv_avg_error": round(sum(tv) / n, 1)}
    head = score([(_first(r)[1], r["final"]) for r in rows])
    bands = []
    for b in HORIZONS:
        pairs = [((r.get("h") or {})[b], r["final"]) for r in rows if b in (r.get("h") or {})]
        if not pairs and b == "near":     # trips saved before 1.9.3 only know their 2-stops-away estimate
            pairs = [(r, r["final"]) for r in rows if not r.get("h")]
        if pairs:
            bands.append({"horizon": b, **score(pairs)})
    return {**head, "days": ACC_DAYS, "horizons": bands, "push": push}


# ---------------------------------------------------------------- alerts (what's worth a push)

ALERT_STEP = int(O.get("alert_step_minutes", 5) or 5)   # push again only when it gets this much worse
ALERT_GAP = 300                                          # at most one delay push per trip every 5 minutes
ALERT_HOLD = 2                                           # an estimate must hold for 2 polls before it's pushed


def _alert_clock():
    return time.time()


def _alert_text(kind, tr, x, n, trains, extra):
    t, frm = x["planned"], tr["from"]
    if kind == "cancelled":
        nxt = next((y for y in trains if y["minutes"] > x["minutes"] and y["status"] != "cancelled"
                    and not y["departed"]), None)
        tail = extra["bus"] if extra.get("bus") else (T("a_next", t=nxt["expected"]) if nxt else "")
        return T("a_cancel", t=t), (T("a_cancel_m", t=t, f=frm, x=x["to"]) + " " + tail).strip()
    if kind == "delayed":
        return T("a_delay", t=t, n=n), T("a_delay_m", f=frm, e=x["expected"])
    if kind == "predicted":
        p = x.get("prediction") or {}
        basis = extra.get("basis") or ""
        conf = confidence_text(p)
        v = T("a_ontime") if x["delay"] < 1 else f"+{x['delay']} min"
        e = (datetime.combine(date.today(), hm(t)) + timedelta(minutes=n)).strftime("%H:%M")
        return T("a_pred", t=t, n=n), " ".join(b for b in (basis + (f" ({conf})" if conf else "") + "." if basis else "",
                                                          T("a_pred_m", v=v, e=e)) if b)
    if kind == "recovered":
        return T("a_ok", t=t), T("a_ok_m", f=frm, e=x["expected"])
    if kind == "track":
        was = T("a_was", x=x["previous_track"]) if x.get("previous_track") else ""
        return T("a_track", t=t, x=x["track"]), T("a_track_m", w=was)
    return T("a_dis", x=extra["header"]), extra.get("description") or T("a_dis_m", t=t)


def alert_step(tr, trains, f, now, dis=(), bus=None, basis=None):
    """Decide whether anything happened that is worth a push, and remember it (survives restarts).

    Per train you travel on (your usual departures, or the shown train when none are set):
      - cancelled, a track change and a new disruption: pushed at once, once each
      - late: Trafikverket's delay, or the app's estimate using the low end of its usual range (it moves less);
        the first push when it reaches your threshold, then only when it is ALERT_STEP min worse than the last
        push, never for small ups and downs; an estimate must hold for ALERT_HOLD polls in a row first, and delay
        pushes are at most one per ALERT_GAP seconds
      - "on time again": once, only after a push, when it has been under the threshold for ALERT_HOLD polls
    At most one push per poll (the most important); the rest follow on the next polls.
    Returns the current alert {id, kind, train, title, message, time} (the newest one sent today) or None."""
    day = now.date().isoformat()
    picks = usual_match(tr["usual"], [x["planned"] for x in trains])
    mine = [x for x in trains if (x["planned"] in picks if usual_list(tr["usual"]) else (f is not None and x["id"] == f["id"]))]
    with HIST_LOCK:
        h = load_hist()
        st = h.setdefault("_alerts", {}).get(tr["key"])
        if not st or st.get("date") != day:
            st = {"date": day, "trains": {}, "seq": 0, "last": None, "last_delay_push": 0, "dis": []}
        before = json.dumps(st, sort_keys=True)
        cands = []                        # (priority, kind, train, minutes, extra)
        for x in mine:
            if x["departed"] and x["status"] != "cancelled":
                continue
            s = st["trains"].setdefault(str(x["id"]), {"level": 0, "seen": [], "ok": 0, "cancel": False,
                                                       "tracks": [], "recovered": False})
            if x["status"] == "cancelled":
                if not s["cancel"]:
                    cands.append((0, "cancelled", x, 0, {"bus": bus}))
                continue
            if x.get("track_changed") and x.get("track") and x["track"] not in s["tracks"]:
                cands.append((2, "track", x, 0, {}))
            p = x.get("prediction") if x.get("likely_late") else None
            est = None
            if p:
                low = p["range"][0] if p.get("range") else p["delay"]
                est = max(THRESH, min(p["delay"], low))
            confirmed = x["delay"] if x["delay"] >= THRESH else None
            m = max(confirmed or 0, est or 0)
            s["seen"] = (s["seen"] + [m])[-ALERT_HOLD:]
            if m >= THRESH:
                s["ok"] = 0
                held = len(s["seen"]) >= ALERT_HOLD and min(s["seen"]) >= THRESH
                kind = "delayed" if confirmed else "predicted"
                # the level to push is what has held (the smaller of the last polls), unless Trafikverket says so
                lvl = m if confirmed else min(s["seen"])
                due = _alert_clock() - st["last_delay_push"] >= ALERT_GAP
                if s["level"] == 0 and (confirmed or held):
                    cands.append((1, kind, x, lvl, {"basis": basis if x is f else None}))
                elif s["level"] and lvl >= s["level"] + ALERT_STEP and (confirmed or held) and due:
                    cands.append((1, kind, x, lvl, {"basis": basis if x is f else None}))
            elif s["level"]:
                s["ok"] += 1
                if s["ok"] >= ALERT_HOLD and not s["recovered"]:
                    cands.append((3, "recovered", x, 0, {}))
        if f is not None and dis:
            d = dis[0]
            if d["header"] not in st["dis"] and any(x is f or x["id"] == f["id"] for x in mine):
                cands.append((4, "disruption", f, 0, {"header": d["header"], "description": d.get("description")}))
        if cands:
            _, kind, x, n, extra = sorted(cands, key=lambda c: c[0])[0]
            s = st["trains"].get(str(x["id"]))
            if kind == "cancelled":
                s["cancel"] = True
            elif kind == "track":
                s["tracks"].append(x["track"])
            elif kind in ("delayed", "predicted"):
                s["level"], s["recovered"] = n, False
                st["last_delay_push"] = _alert_clock()
                if kind == "predicted":
                    ps = h.setdefault("_push_pending", {}).setdefault(tr["key"], {})
                    ps.setdefault(f"{day}:{x['id']}", {"date": day, "id": str(x["id"]), "minutes": n})
            elif kind == "recovered":
                s["level"], s["recovered"], s["ok"] = 0, True, 0
            elif kind == "disruption":
                st["dis"].append(extra["header"])
            title, msg = _alert_text(kind, tr, x, n, trains, extra)
            st["seq"] += 1
            st["last"] = {"id": f"{day}:{tr['key']}:{st['seq']}", "kind": kind, "train": x["planned"],
                          "minutes": n or None, "title": title, "message": msg, "time": now.strftime("%H:%M")}
        if json.dumps(st, sort_keys=True) != before:
            h["_alerts"][tr["key"]] = st
            save_hist(h)
        return st["last"]


def settle_pushes(key, day, trains):
    """Score "likely late" pushes once the train has left: was it really late (and about that late)?"""
    pend = read_hist().get("_push_pending", {}).get(key, {})
    done = [x for x in trains if x["departed"] and x["status"] != "cancelled" and f"{day.isoformat()}:{x['id']}" in pend]
    if not done:
        return
    with HIST_LOCK:
        h = load_hist()
        pend = h.setdefault("_push_pending", {}).setdefault(key, {})
        sc = h.setdefault("_push_score", {}).setdefault(key, {})
        for x in done:
            v = pend.pop(f"{day.isoformat()}:{x['id']}", None)
            if v:
                sc[f"{day.isoformat()}:{x['id']}"] = {**v, "final": x["delay"]}
        cut = (day - timedelta(days=2)).isoformat()
        for k in [k for k, v in pend.items() if v["date"] < cut]:
            del pend[k]
        for k in sorted(sc)[:-500]:
            del sc[k]
        save_hist(h)


# ---------------------------------------------------------------- MQTT (optional)

_mqtt = {"configured": set(), "cleaned": set(), "error": None, "n": 0}


def _mqtt_str(text):
    b = text.encode()
    return struct.pack("!H", len(b)) + b


def _mqtt_len(n):
    out = b""
    while True:
        d, n = n % 128, n // 128
        out += bytes([d | (0x80 if n else 0)])
        if not n:
            return out


def _recv(sock, n):
    buf = b""
    while len(buf) < n:
        c = sock.recv(n - len(buf))
        if not c:
            raise OSError("MQTT broker closed the connection")
        buf += c
    return buf


def mqtt_broker():
    """Broker from the options, otherwise the one Home Assistant provides (the Mosquitto app)."""
    host = opt("mqtt_host")
    if host:
        return {"host": host, "port": int(O.get("mqtt_port") or 1883), "username": opt("mqtt_username"),
                "password": opt("mqtt_password"), "ssl": False}
    tok = os.environ.get("SUPERVISOR_TOKEN")
    if not tok:
        return None
    req = urllib.request.Request("http://supervisor/services/mqtt", headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.load(r).get("data") or {}
    return {"host": d["host"], "port": int(d.get("port") or 1883), "username": d.get("username") or "",
            "password": d.get("password") or "", "ssl": bool(d.get("ssl"))}


def mqtt_publish(broker, msgs):
    """Publish [(topic, payload, retain)] at QoS 0 over one short MQTT 3.1.1 connection."""
    sock = socket.create_connection((broker["host"], broker["port"]), timeout=10)
    if broker.get("ssl"):
        sock = ssl.create_default_context().wrap_socket(sock, server_hostname=broker["host"])
    try:
        _mqtt["n"] += 1   # a fresh client id per connection, so the broker never drops an earlier one mid-publish
        flags, tail = 0x02, _mqtt_str(f"morning_train_{os.getpid()}_{_mqtt['n']}")
        if broker.get("username"):
            flags |= 0x80
            tail += _mqtt_str(broker["username"])
            if broker.get("password"):
                flags |= 0x40
                tail += _mqtt_str(broker["password"])
        body = _mqtt_str("MQTT") + bytes([4, flags]) + struct.pack("!H", 30) + tail
        sock.sendall(bytes([0x10]) + _mqtt_len(len(body)) + body)
        ack = _recv(sock, 4)
        if ack[0] != 0x20 or ack[3] != 0:
            raise OSError(f"MQTT broker refused the connection (code {ack[3]})")
        for topic, payload, retain in msgs:
            body = _mqtt_str(topic) + (payload if isinstance(payload, bytes) else str(payload).encode())
            sock.sendall(bytes([0x30 | (1 if retain else 0)]) + _mqtt_len(len(body)) + body)
        sock.sendall(b"\xe0\x00")
        # Wait for the broker to close its side: it does so only after handling everything sent before DISCONNECT.
        sock.settimeout(3)
        try:
            while sock.recv(64):
                pass
        except OSError:
            pass
    finally:
        sock.close()


def mqtt_messages(tr, state_, attrs, with_config, running=True):
    base = f"morning_train/{tr['key']}"
    msgs = []
    if with_config:
        # State and attributes travel in ONE message, so Home Assistant updates them together. With two topics an
        # automation could fire on the new state while still seeing the old attributes.
        cfg = {"name": tr["label"], "unique_id": f"morning_train_{tr['key']}",
               "default_entity_id": f"sensor.{tr['key']}_train", "icon": "mdi:train",
               "state_topic": f"{base}/state", "value_template": "{{ value_json.state }}",
               "json_attributes_topic": f"{base}/state", "json_attributes_template": "{{ value_json.attributes | tojson }}",
               "expire_after": 1800, "availability_topic": f"{base}/availability",
               "device": {"identifiers": ["morning_train"], "name": "Morning Train",
                          "manufacturer": "Trafikverket open data", "model": "Home Assistant app"}}
        msgs.append((f"homeassistant/sensor/morning_train/{tr['key']}/config", json.dumps(cfg), True))
    # State before "online": Home Assistant must never show the previous day's retained state when the sensor comes
    # back (that briefly showed Friday's delay on Monday morning and the notification automation fired on it).
    # Going offline also replaces the retained state, so nothing stale is left on the broker.
    msgs.append((f"{base}/state", json.dumps({"state": state_ if running else "no_service",
                                              "attributes": attrs if running else {}}), True))
    msgs.append((f"{base}/availability", "online" if running else "offline", True))
    return msgs


def _core(method, path, body=None):
    tok = os.environ.get("SUPERVISOR_TOKEN")
    if not tok:
        return
    req = urllib.request.Request(f"http://supervisor/core/api/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10)


_DAY = re.compile(r"\d{4}-\d\d-\d\d$")
_STATUS = ("on_time", "delayed", "cancelled")


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _clean_hist(h):
    """Keep only well-formed entries, so a damaged or hand-edited file can't break the page or the learning."""
    if not isinstance(h, dict):
        return {}
    if h and all(isinstance(k, str) and _DAY.match(k) for k in h):
        h = {"morning": h}                                            # 1.0 format
    out = {}
    for k, v in h.items():
        if not isinstance(k, str) or not isinstance(v, dict):
            continue
        if k == "_trips":
            out[k] = {key: {i: r for i, r in g.items()
                            if isinstance(r, dict) and _num(r.get("final")) and isinstance(r.get("up"), dict)
                            and isinstance(r.get("date"), str)
                            and all(isinstance(u, list) and len(u) == 2 and _num(u[0]) and _num(u[1])
                                    for u in r["up"].values())
                            and isinstance(r.get("wx", []), list)}
                      for key, g in v.items() if isinstance(g, dict)}
        elif k == "_months":
            out[k] = {key: {m: {p: r for p, r in rows.items() if isinstance(r, dict)
                                and all(_num(r.get(f)) for f in ("n", "on_time", "delayed", "cancelled", "delay_sum", "max"))}
                            for m, rows in g.items() if isinstance(rows, dict)}
                      for key, g in v.items() if isinstance(g, dict)}
        elif k == "_weather":
            out[k] = {hr: fl for hr, fl in v.items() if isinstance(fl, list) and all(isinstance(x, str) for x in fl)}
        elif k in ("_pending", "_accuracy"):
            out[k] = {key: {i: r for i, r in g.items() if isinstance(r, dict) and isinstance(r.get("date"), str)}
                      for key, g in v.items() if isinstance(g, dict)}
        elif k.startswith("_"):
            out[k] = v
        else:
            out[k] = {d: {i: x for i, x in trains.items()
                          if isinstance(x, dict) and isinstance(x.get("planned"), str)
                          and x.get("status") in _STATUS and _num(x.get("delay"))}
                      for d, trains in v.items() if isinstance(d, str) and _DAY.match(d) and isinstance(trains, dict)}
    return out


_read_cache = {"sig": None, "h": {}}


def read_hist():
    """History for reading only (never modify it): parsed once per change of the file instead of on every lookup.
    Writers use load_hist(), which gives them their own copy."""
    try:
        st = os.stat(HIST)
        key = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return {}
    if _read_cache["sig"] != key:
        _read_cache["h"] = load_hist()
        _read_cache["sig"] = key
    return _read_cache["h"]


def load_hist():
    try:
        with open(HIST) as fh:
            raw = fh.read()
    except FileNotFoundError:
        return {}
    except OSError as e:
        print("history: can't read", e)
        return {}
    try:
        return _clean_hist(json.loads(raw))
    except ValueError:
        # Keep the damaged file for inspection instead of silently starting over on top of it.
        bad = f"{HIST}.broken-{datetime.now(TZ):%Y%m%d-%H%M%S}"
        try:
            os.replace(HIST, bad)
            print(f"history: {HIST} was damaged and is kept as {bad}; starting a new history")
        except OSError:
            pass
        return {}


def record(day, key, trains):
    """Save today's trains in the day-by-day history. Only a change is written: this runs every minute."""
    rows = {x["id"]: {"planned": x["planned"], "delay": x["delay"], "status": x["status"],
                      **({"ahead": [x["ahead"]["delay"], x["ahead"]["gap"]]} if x.get("ahead") else {})}
            for x in trains}
    with HIST_LOCK:
        if read_hist().get(key, {}).get(day.isoformat()) == rows:
            return
        h = load_hist()
        h.setdefault(key, {})[day.isoformat()] = rows
        for k in list(h):
            if k.startswith("_"):
                continue
            for d in sorted(h[k])[:-60]:        # older days live on as monthly totals for the report
                _fold(h.setdefault("_months", {}).setdefault(k, {}), d, h[k][d])
                del h[k][d]
            mo = h.get("_months", {}).get(k, {})
            for m in sorted(mo)[:-36]:
                del mo[m]
        save_hist(h)


def usual_list(usual):
    """ "6:42; 07:12" -> ["06:42", "07:12"] (same form as the timetable)."""
    out = []
    for u in (usual or "").replace(";", ",").split(","):
        m = re.match(r"^\s*(\d{1,2}):(\d\d)\s*$", u)
        if m:
            out.append(f"{int(m.group(1)):02d}:{m.group(2)}")
        elif u.strip():
            out.append(u.strip())
    return out


USUAL_SLACK = 3      # minutes a usual departure may differ from the timetable (which shifts a little now and then)


def usual_match(usual, planned, exact_first=True):
    """The departures in `planned` ("HH:MM") that are your usual ones: the exact time, or else the nearest within
    USUAL_SLACK minutes. exact_first=False takes every one within the slack (a month can hold both 07:38 and 07:39)."""
    def mins(s):
        return int(s[:2]) * 60 + int(s[3:5])
    planned, out = {p for p in planned if re.fullmatch(r"\d\d:\d\d", p)}, set()
    for u in usual_list(usual):
        if u in planned and exact_first:
            out.add(u)
        elif re.fullmatch(r"\d\d:\d\d", u):
            near = sorted((abs(mins(p) - mins(u)), p) for p in planned if abs(mins(p) - mins(u)) <= USUAL_SLACK)
            out.update(p for _, p in (near[:1] if exact_first else near))
    return out


def usual_missing(usual, trains):
    """Usual departures that match no train today (a changed timetable or a typo): they would never give an alert."""
    planned = [x["planned"] for x in trains]
    return [u for u in usual_list(usual) if not usual_match(u, planned)] if trains else []


def focus(trains, now, usual=""):
    """The train to show. With usual departures (e.g. "06:42,07:12"), follow the first of them that hasn't left yet;
    once they have all left, move on to the next train in the window that hasn't left (missed yours, or going later).
    After the last train of the window has left, keep showing it."""
    if not trains:
        return None
    cur = now.hour * 60 + now.minute

    def upcoming(pool):
        return next((x for x in pool if not x["departed"] and x["minutes"] + x["delay"] >= cur - 1), None)
    picks = usual_match(usual, [x["planned"] for x in trains])
    mine = [x for x in trains if x["planned"] in picks]
    return upcoming(mine) or upcoming(trains) or trains[-1]


def history_view(key, usual=""):
    h, rows = read_hist().get(key, {}), []
    for d in sorted(h)[-14:]:
        ts = list(h[d].values())
        order = {"cancelled": 2, "delayed": 1, "on_time": 0}
        picks = usual_match(usual, [x["planned"] for x in ts])
        mine = [x for x in ts if x["planned"] in picks]
        pick = max(mine or ts, key=lambda x: (order[x["status"]], x["delay"])) if (mine or ts) else None
        rows.append({"date": d, **(pick or {"status": "none", "delay": 0})})
    return rows


def sensor_attributes(tr, f):
    st = state["trips"].get(tr["key"], {})
    p = f and f.get("prediction")
    dis = st.get("disruptions") or [] if f else []
    acc = st.get("accuracy") or {}
    wx = f and st.get("weather")
    mon = (st.get("report") or [None])[0]
    bl = ((st.get("bus") or {}).get("list") or []) if f else []
    picks = usual_match(tr["usual"], [x["planned"] for x in st.get("trains") or []])
    nob = sorted(x["planned"] for x in st.get("trains") or []
                 if x.get("no_bike") and not x["departed"] and (x["planned"] in picks if tr["usual"] else x is f))
    nb = next((b for b in bl if not b["cancelled"] and not b.get("gone")), None)
    return {
        "from": tr["from"], "to": tr["to"], "usual_departures": usual_list(tr["usual"]),
        "planned": f and f["planned"], "expected": f and f["expected"],
        "delay_minutes": f and f["delay"], "destination": f and f["to"],
        "track": f and f.get("track"), "track_changed": bool(f and f.get("track_changed")),
        "previous_track": f and f.get("previous_track"),
        "likely_late": bool(f and f.get("likely_late")),
        "predicted_delay_minutes": (p or {}).get("delay"),
        "predicted_expected": (p or {}).get("expected"),
        "prediction_basis": sensor_basis(f),
        "prediction_range": p and p.get("range") and f'{p["range"][0]}–{p["range"][1]}',
        "prediction_confidence_percent": p and (p.get("confidence") or {}).get("percent"),
        "prediction_confidence": confidence_text(p),
        "train_ahead": f and f.get("ahead") and {k: f["ahead"][k] for k in ("planned", "delay")},
        "no_bike": bool(f and f.get("no_bike")),
        "bike_note": f and f.get("bike"),
        "no_bike_usual": nob,
        "prediction_method": (p or {}).get("method"),
        "prediction_accuracy": acc.get("app_within_2"), "prediction_accuracy_trips": acc.get("trips", 0),
        "push_accuracy": (acc.get("push") or {}).get("percent"), "pushes_scored": (acc.get("push") or {}).get("sent", 0),
        "alert_id": (st.get("alert") or {}).get("id"), "alert_kind": (st.get("alert") or {}).get("kind"),
        "alert_title": (st.get("alert") or {}).get("title"), "alert_message": (st.get("alert") or {}).get("message"),
        "alert_train": (st.get("alert") or {}).get("train"),
        "disruption": dis[0]["header"] if dis else None, "disruptions": dis,
        "nearby_disruptions": [d["header"] for d in (st.get("nearby") or [])] if f else [],
        "weather": wx and {k: wx.get(k) for k in ("time", "temp", "wind", "gust", "precip")},
        "weather_conditions": (wx or {}).get("flags") or [],
        "weather_extra_minutes": ((wx or {}).get("effect") or {}).get("extra"),
        "buses": [{k: b[k] for k in ("line", "planned", "expected", "arrives", "cancelled")} for b in bl],
        "next_bus": nb and f'{nb["expected"]} ({nb["line"]})',
        "next_bus_arrives": nb and nb["arrives"],
        "punctuality_month": mon and mon["label"],
        "punctuality_percent": mon and mon["all"]["on_time_pct"],
        "punctuality_avg_delay": mon and mon["all"]["avg_delay"],
        "punctuality_cancelled": mon and mon["all"]["cancelled"],
        "punctuality_trips": mon and mon["all"]["trips"]}


def sensor_basis(f):
    p = f and f.get("prediction")
    if not p:
        return None
    if p["method"] == "outlook":
        return T("basis_outlook", c=T("wx_" + p["condition"]), d=p["delay"], n=p["samples"])
    if p["method"] == "knock_on":
        return T("basis_knock", x=p["ahead"], d=p["ahead_delay"], n=p["delay"])
    return T("basis", d=p["observed"], x=p["station"], n=p["stops_left"])


def publish(tr, f, running=True):
    """running=False: this trip doesn't run today (weekday trips at weekends and vice versa): the sensor is
    unavailable instead of "no_service"."""
    state_ = f["status"] if f else ("no_service" if running else "unavailable")
    attrs = sensor_attributes(tr, f)
    if MQTT_ON:
        try:
            broker = mqtt_broker()
            if broker:
                key = tr["key"]
                if key not in _mqtt["cleaned"]:
                    try:   # remove the old REST sensor so the MQTT entity can take its entity id
                        _core("DELETE", f"states/sensor.{key}_train")
                    except Exception:
                        pass
                    _mqtt["cleaned"].add(key)
                first = key not in _mqtt["configured"]
                mqtt_publish(broker, mqtt_messages(tr, state_, attrs, first, running))
                if first:
                    print(f"MQTT: sensor.{key}_train published to {broker['host']}:{broker['port']}")
                _mqtt["configured"].add(key)
                if _mqtt["error"]:
                    print("MQTT working again")
                _mqtt["error"] = None
                return
            if not _mqtt.get("no_broker"):
                print("MQTT: no broker found (install the Mosquitto broker app or set mqtt_host); using the REST sensor")
                _mqtt["no_broker"] = True
        except Exception as e:
            if str(e) != _mqtt["error"]:
                print("MQTT publish failed:", e)
            _mqtt["error"] = str(e)
            if tr["key"] in _mqtt["configured"]:
                return     # the MQTT entity exists; don't create a second sensor through the REST API
    try:
        _core("POST", f"states/sensor.{tr['key']}_train",
              {"state": state_, "attributes": {"friendly_name": T("sensor", x=tr["label"]), "icon": "mdi:train", **attrs}})
    except Exception as e:
        print("HA publish failed:", e)


def refresh(now):
    active_trips = trips_for(now.date())
    try:
        forecast()                      # keeps the hourly weather log going, also between trips
    except Exception as e:
        print("weather failed:", e)
    for tr in TRIPS:
        if tr not in active_trips:
            publish(tr, None, running=False)
    for tr in active_trips:
        s = state["trips"][tr["key"]]
        try:
            lead = AHEAD_GAP if tr in WORK_TRIPS and hm(tr["start"]) >= dtime(1, 0) else 0
            got = fetch(now.date(), tr, lead)
            ws = hm(tr["start"]).hour * 60 + hm(tr["start"]).minute
            trains = [x for x in got if x["minutes"] >= ws] if lead else got
            mark_ahead(trains, [x for x in got if x["minutes"] < ws] if lead else ())
            mark_tracks(now.date(), trains)
            settle_predictions(tr["key"], now.date(), trains)
            f = focus(trains, now, tr["usual"])
            missing = usual_missing(tr["usual"], trains)
            if missing != s.get("usual_missing", []):
                if missing:
                    print(f"{tr['key']}: no train at {', '.join(missing)} today, check your usual departures")
            route, wx = None, None
            if f and f["status"] != "cancelled":
                try:
                    route = route_for(f["id"], now.date(), tr)
                except Exception as e:
                    print(tr["key"], "route failed:", e)
                p = route and route.get("prediction")
                wx = None
                try:
                    wx, wp = outlook(tr["key"], f, now.date())
                    if not p and not f["departed"]:
                        p = wp                  # train not under way yet: today's weather is the early signal
                except Exception as e:
                    print(tr["key"], "weather outlook failed:", e)
                try:
                    p, f["knock_on"] = knock_on_prediction(tr["key"], f, now.date(), p)
                except Exception as e:
                    print(tr["key"], "knock-on failed:", e)
                if p:
                    p["confidence"] = confidence(tr["key"], p["method"], now.date())
                f["prediction"] = p
                # "Likely late": our prediction says late before Trafikverket's own estimate does
                f["likely_late"] = bool(p and not f["departed"] and p["delay"] >= THRESH and p["delay"] > f["delay"])
                if p and not f["departed"] and ((p.get("stops_left") or 0) >= 2 or p["method"] in ("outlook", "knock_on")):
                    note_prediction(tr["key"], now.date(), f, p)
            try:
                stations = {x["sig"] for x in (route or {}).get("stops", [])} | {sig(tr["from"]), sig(tr["to"])}
                found = disruptions_for(stations, now, until=datetime.combine(now.date(), hm(tr["end"]), TZ))
                dis, near = split_disruptions(found, tr, trains, now)
            except Exception as e:
                print(tr["key"], "traffic messages failed:", e)
                dis, near = s.get("disruptions") or [], s.get("nearby") or []
            try:
                bc = bus_card(tr, f, now, trains)
            except Exception as e:
                print(tr["key"], "bus times failed:", e)
                bc = None
            if trains:
                record(now.date(), tr["key"], trains)
            al, opts = s.get("alert"), None
            try:
                if trouble_train(tr, f, trains, now)[0]:
                    opts = travel_options(tr, f, trains, now)
            except Exception as e:
                print(tr["key"], "travel options failed:", e)
            try:
                settle_pushes(tr["key"], now.date(), trains)
                al = alert_step(tr, trains, f, now, dis, bus=best_text(opts), basis=sensor_basis(f))
            except Exception as e:
                print(tr["key"], "alerts failed:", e)
            with lock:
                s.update(usual_missing=missing, trains=trains, route=route, error=None, disruptions=dis, nearby=near, weather=wx, bus=bc,
                         accuracy=accuracy(tr["key"], now.date()), alert=al, options=opts,
                         report=monthly_report(tr["key"], tr["usual"], now.date()))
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
    last_backfill = None
    while True:
        now = datetime.now(TZ)
        if HISTORY_DAYS and last_backfill != now.date() and (last_backfill is None or now.hour >= 3):
            last_backfill = now.date()
            threading.Thread(target=backfill, args=(now.date(),), daemon=True).start()
        refresh(now)
        time.sleep(60 if active(now) else 600)


INGRESS = os.environ.get("INGRESS_GATEWAY", "172.30.32.2")   # Home Assistant's ingress proxy
ROUTE_CACHE = {}       # (trip, train, date) -> (fetched at, route) for trains picked on the page
ROUTE_LOCK = threading.Lock()


def picked_route(key, ident, now):
    """The route with arrival times for any of today's trains in a trip (tapped on the page). Only trains the page
    already lists can be asked for. Cached 60 s (10 min once the train has arrived), so tapping around costs
    at most one Trafikverket call per train and minute. Returns None if the train isn't listed."""
    tr = next((x for x in trips_for(now.date()) if x["key"] == key), None)
    if not tr:
        return None
    with lock:
        st = state["trips"].get(key) or {}
        ids = {str(x["id"]) for x in st.get("trains") or []}
        cur = st.get("route")
    if ident not in ids:
        return None
    if cur and str(cur.get("id")) == ident:
        return cur
    k = (key, ident, now.date().isoformat())
    with ROUTE_LOCK:
        hit = ROUTE_CACHE.get(k)
        ttl = 600 if hit and hit[1] and hit[1]["position"]["kind"] == "arrived" else 60
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    r = route_for(ident, now.date(), tr)
    with ROUTE_LOCK:
        for old in [x for x in ROUTE_CACHE if x[2] != k[2]]:
            del ROUTE_CACHE[old]
        ROUTE_CACHE[k] = (time.time(), r)
    return r


CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")


class H(BaseHTTPRequestHandler):
    server_version = "MorningTrain"
    sys_version = ""

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if INGRESS and self.client_address[0] not in (INGRESS, "127.0.0.1", "::1"):
            # Only Home Assistant's ingress may open the page (Home Assistant checks the login there).
            return self._send(403, b"Forbidden", "text/plain; charset=utf-8")
        try:
            self._get()
        except Exception as e:
            print("page request failed:", type(e).__name__, e)
            self._send(500, json.dumps({"error": "internal error"}).encode(), "application/json")

    def _get(self):
        path, _, qs = self.path.partition("?")
        if path.endswith("/api/options"):
            key = (urllib.parse.parse_qs(qs).get("trip") or [""])[0]
            if not re.fullmatch(r"[a-z_]{1,20}", key):
                return self._send(400, b'{"error": "bad request"}', "application/json")
            card = options_for_page(key, datetime.now(TZ))
            if card is None:
                return self._send(404, b'{"error": "no such trip today"}', "application/json")
            return self._send(200, json.dumps(card).encode(), "application/json")
        if path.endswith("/api/bustrip"):
            q = urllib.parse.parse_qs(qs)
            key, bid = (q.get("trip") or [""])[0], (q.get("id") or [""])[0]
            if not re.fullmatch(r"[a-z_]{1,20}", key) or not re.fullmatch(r"[\w.\-]{1,80}:\d{4}-\d{2}-\d{2}", bid):
                return self._send(400, b'{"error": "bad request"}', "application/json")
            now = datetime.now(TZ)
            card = options_for_page(key, now) or {}
            if not any(o["mode"] == "bus" and o["id"] == bid for o in card.get("list") or []):
                return self._send(404, b'{"error": "not one of the buses shown"}', "application/json")
            tid, sd = bid.rsplit(":", 1)
            try:
                stops = bus_stops(tid, sd, now)
            except Exception as e:
                print("bus trip failed:", type(e).__name__)
                return self._send(502, b'{"error": "bus trip unavailable"}', "application/json")
            return self._send(200, json.dumps({"id": bid, "stops": stops}).encode(), "application/json")
        if path.endswith("/api/route"):
            q = urllib.parse.parse_qs(qs)
            key, ident = (q.get("trip") or [""])[0], (q.get("train") or [""])[0]
            if not re.fullmatch(r"[a-z_]{1,20}", key) or not re.fullmatch(r"\d{1,8}", ident):
                return self._send(400, b'{"error": "bad request"}', "application/json")
            r = picked_route(key, ident, datetime.now(TZ))
            if r is None:
                return self._send(404, b'{"error": "no such train today"}', "application/json")
            return self._send(200, json.dumps(r).encode(), "application/json")
        if path.endswith("/api/status"):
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
                data = {"trips": trips, "mode": "dayoff" if off else "workday", "day_label": day_name(label), "lang": LANG,
                        "default": "to_uppsala" if off else ("morning" if now.hour < 12 else "evening"),
                        "now_min": now.hour * 60 + now.minute, "updated": state["updated"]}
            body, ctype = json.dumps(data).encode(), "application/json"
        else:
            with open(os.path.join(WEB, "index.html"), "rb") as fh:
                body, ctype = fh.read(), "text/html; charset=utf-8"
        self._send(200, body, ctype)


if __name__ == "__main__":
    print("MQTT:", "on, entities will be created via MQTT discovery" if MQTT_ON
          else "off (turn on the mqtt option to get real Home Assistant entities)")
    threading.Thread(target=poll, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8099), H).serve_forever()

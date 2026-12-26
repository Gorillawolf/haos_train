"""Trafikverket's open API: trains, routes, arrivals, traffic messages and track changes."""
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, time as dtime, timedelta
from xml.sax.saxutils import escape

from common import KEY, O, THRESH, TZ, _public, hm, mins_between, t

API = "https://api.trafikinfo.trafikverket.se/v2/data.json"
sigs = {}
SHOW_DISRUPTIONS = O.get("disruptions", True) is not False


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


_arr_cache = {}          # (trip key, day) -> (at, {ident: (planned, expected, cancelled)})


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

"""Early delay estimates learned from earlier trips, and how often they turn out right."""
import time
from datetime import datetime, timedelta

from common import O, T, THRESH, TZ, _num, hm, median, mins_between, quantile, t, trips_for
from trafikverket import fetch, name_of, observed, route_raw, sig
from history import HIST_LOCK, load_hist, read_hist, save_hist, save_trip, trips_learned
from weather import WX_FLAGS, conditions, weather_at

# Extra minutes a late train typically loses per remaining stop. Used until enough history has been learned.
GROWTH_DEFAULT = float(O.get("delay_growth_per_stop", 0.5) or 0)
HISTORY_DAYS = int(O.get("history_days", 30) or 0)  # days of Trafikverket history to learn from (0 = off)
MIN_SAMPLES = 4      # trips needed before a learned pattern is trusted
RANGE_SAMPLES = 6    # trips needed before a "usually X-Y min" range is shown
LOOKBACK_STOPS = 8   # how many stops before mine to learn from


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

"""Morning Train: polls the sources every minute and serves the page."""
import json
import os
import re
import threading
import time
import urllib.parse
from datetime import datetime, time as dtime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from common import (
    LANG, THRESH, TRIPS, TZ, WORK_TRIPS, _hm_dt, day_name, day_off, focus, hm, lock, state, trips_for,
    usual_missing)
from trafikverket import disruptions_for, fetch, mark_tracks, sig, split_disruptions
from history import history_view, monthly_report, record
from weather import forecast
from predict import (
    AHEAD_GAP, HISTORY_DAYS, accuracy, backfill, confidence, knock_on_prediction, mark_ahead, note_prediction,
    outlook, route_for, settle_predictions)
from travel import best_text, bus_card, bus_stops, options_for_page, travel_options, trouble_train
from alerts import alert_step, settle_pushes
from sensors import MQTT_ON, publish, sensor_basis

WEB = os.environ.get("WEB_DIR", "/app/web")


def attempt(what, fn, *args, default=None):
    """Run one part of a poll. If it fails, log it and carry on with the default, so the rest still shows."""
    try:
        return fn(*args)
    except Exception as e:
        print(what, "failed:", e)
        return default


def estimate(tr, f, now):
    """Where the shown train is, its weather, and the best estimate of how late it will be (added to `f`)."""
    key, day = tr["key"], now.date()
    route = attempt(f"{key} route", route_for, f["id"], day, tr)
    p = route and route.get("prediction")
    wx, early = attempt(f"{key} weather outlook", outlook, key, f, day, default=(None, None))
    if not p and not f["departed"]:
        p = early                       # train not under way yet: today's weather is the early signal
    p, f["knock_on"] = attempt(f"{key} knock-on", knock_on_prediction, key, f, day, p, default=(p, None))
    if p:
        p["confidence"] = confidence(key, p["method"], day)
    f["prediction"] = p
    # "Likely late": our prediction says late before Trafikverket's own estimate does
    f["likely_late"] = bool(p and not f["departed"] and p["delay"] >= THRESH and p["delay"] > f["delay"])
    if p and not f["departed"] and ((p.get("stops_left") or 0) >= 2 or p["method"] in ("outlook", "knock_on")):
        note_prediction(key, day, f, p)
    return route, wx


def traffic(tr, route, trains, now):
    """Disruptions on the way: (those hitting your trains, those only nearby)."""
    stations = {x["sig"] for x in (route or {}).get("stops", [])} | {sig(tr["from"]), sig(tr["to"])}
    return split_disruptions(disruptions_for(stations, now, until=_hm_dt(now.date(), tr["end"])), tr, trains, now)


def alerts(tr, trains, f, now, dis, opts):
    settle_pushes(tr["key"], now.date(), trains)
    return alert_step(tr, trains, f, now, dis, bus=best_text(opts), basis=sensor_basis(f))


def refresh_trip(tr, now):
    """Fetch one trip and work out everything the page, the sensor and the alerts need."""
    key, day, s = tr["key"], now.date(), state["trips"][tr["key"]]
    lead = AHEAD_GAP if tr in WORK_TRIPS and hm(tr["start"]) >= dtime(1, 0) else 0
    got, first = fetch(day, tr, lead), hm(tr["start"]).hour * 60 + hm(tr["start"]).minute
    trains = [x for x in got if x["minutes"] >= first] if lead else got
    mark_ahead(trains, [x for x in got if x["minutes"] < first] if lead else ())
    mark_tracks(day, trains)
    settle_predictions(key, day, trains)
    f = focus(trains, now, tr["usual"])
    missing = usual_missing(tr["usual"], trains)
    if missing and missing != s.get("usual_missing"):
        print(f"{key}: no train at {', '.join(missing)} today, check your usual departures")
    route, wx = estimate(tr, f, now) if f and f["status"] != "cancelled" else (None, None)
    dis, near = attempt(f"{key} traffic messages", traffic, tr, route, trains, now,
                        default=(s.get("disruptions") or [], s.get("nearby") or []))
    bus = attempt(f"{key} bus times", bus_card, tr, f, now, trains)
    if trains:
        record(day, key, trains)
    opts = None
    if trouble_train(tr, f, trains, now)[0]:
        opts = attempt(f"{key} travel options", travel_options, tr, f, trains, now)
    alert = attempt(f"{key} alerts", alerts, tr, trains, f, now, dis, opts, default=s.get("alert"))
    with lock:
        s.update(usual_missing=missing, trains=trains, route=route, error=None, disruptions=dis, nearby=near, weather=wx,
                 bus=bus, accuracy=accuracy(key, day), alert=alert, options=opts,
                 report=monthly_report(key, tr["usual"], day))
    publish(tr, f)


def refresh(now):
    active_trips = trips_for(now.date())
    attempt("weather", forecast)        # keeps the hourly weather log going, also between trips
    for tr in TRIPS:
        if tr not in active_trips:
            publish(tr, None, running=False)
    for tr in active_trips:
        try:
            refresh_trip(tr, now)
        except Exception as e:
            with lock:
                state["trips"][tr["key"]]["error"] = f"{type(e).__name__}: {e}"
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


def status(now):
    """Everything the page shows, for the trips that run today."""
    off, label = day_off(now.date())
    with lock:
        trips = {}
        for tr in trips_for(now.date()):
            st = state["trips"][tr["key"]]
            trips[tr["key"]] = {**st, "focus": focus(st["trains"], now, tr["usual"]),
                                **{k: tr[k] for k in ("label", "sub", "from", "to")}, "window": [tr["start"], tr["end"]],
                                "history": history_view(tr["key"], tr["usual"])}
        return {"trips": trips, "mode": "dayoff" if off else "workday", "day_label": day_name(label), "lang": LANG,
                "default": "to_uppsala" if off else ("morning" if now.hour < 12 else "evening"),
                "now_min": now.hour * 60 + now.minute, "updated": state["updated"]}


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
            self._json({"error": "internal error"}, 500)

    def _json(self, data, code=200):
        self._send(code, json.dumps(data).encode(), "application/json")

    def _get(self):
        path, _, qs = self.path.partition("?")
        q = {k: v[0] for k, v in urllib.parse.parse_qs(qs).items()}
        for name, answer in (("options", self._options), ("bustrip", self._bustrip), ("route", self._route)):
            if path.endswith(f"/api/{name}"):
                if not re.fullmatch(r"[a-z_]{1,20}", q.get("trip", "")):
                    return self._json({"error": "bad request"}, 400)
                return answer(q, datetime.now(TZ))
        if path.endswith("/api/status"):
            return self._json(status(datetime.now(TZ)))
        with open(os.path.join(WEB, "index.html"), "rb") as fh:
            self._send(200, fh.read(), "text/html; charset=utf-8")

    def _options(self, q, now):
        card = options_for_page(q["trip"], now)
        return self._json({"error": "no such trip today"}, 404) if card is None else self._json(card)

    def _bustrip(self, q, now):
        bid = q.get("id", "")
        if not re.fullmatch(r"[\w.\-]{1,80}:\d{4}-\d{2}-\d{2}", bid):
            return self._json({"error": "bad request"}, 400)
        card = options_for_page(q["trip"], now) or {}
        if not any(o["mode"] == "bus" and o["id"] == bid for o in card.get("list") or []):
            return self._json({"error": "not one of the buses shown"}, 404)
        try:
            stops = bus_stops(*bid.rsplit(":", 1), now)
        except Exception as e:
            print("bus trip failed:", type(e).__name__)
            return self._json({"error": "bus trip unavailable"}, 502)
        return self._json({"id": bid, "stops": stops})

    def _route(self, q, now):
        if not re.fullmatch(r"\d{1,8}", q.get("train", "")):
            return self._json({"error": "bad request"}, 400)
        r = picked_route(q["trip"], q["train"], now)
        return self._json({"error": "no such train today"}, 404) if r is None else self._json(r)


if __name__ == "__main__":
    print("MQTT:", "on, entities will be created via MQTT discovery" if MQTT_ON
          else "off (turn on the mqtt option to get real Home Assistant entities)")
    threading.Thread(target=poll, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8099), H).serve_forever()

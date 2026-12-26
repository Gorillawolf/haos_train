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
    LANG, THRESH, TRIPS, TZ, WORK_TRIPS, day_name, day_off, focus, hm, lock, state, trips_for, usual_missing)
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

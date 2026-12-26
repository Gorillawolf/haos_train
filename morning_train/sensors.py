"""Publishes the sensors to Home Assistant, over MQTT or the REST API."""
import json
import os
import socket
import ssl
import struct
import urllib.request

from common import O, T, _core, opt, state, usual_list, usual_match
from predict import confidence_text

MQTT_ON = O.get("mqtt", False) is True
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

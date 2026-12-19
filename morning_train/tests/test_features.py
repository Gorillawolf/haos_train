"""Tests for 1.6.0: disruptions, track changes, accuracy, Swedish, learned-trip limit, MQTT and the manifest."""
import json
import os
import socket
import struct
import threading
import urllib.error
import urllib.request
from datetime import date, timedelta

import pytest
import yaml

from conftest import ADDON, SOUTH, at
from test_app import D, NOW, _index, browser, server  # noqa: F401  (shared fixtures)


# ---------------------------------------------------------------- traffic messages

def test_disruptions_only_for_my_route_and_active_now(make_app, fake):
    app = make_app()
    fake.message("Signalfel", ["Tp", "Öb"], at(D, "06:30"), desc="Tågen kan bli försenade.")
    fake.message("Old fault", ["Tp"], at(D, "04:00"), end=at(D, "05:00"))                 # already over
    fake.message("Tomorrow's works", ["Sva"], at(D, "23:00"))                             # not started yet
    fake.message("Somewhere else", ["X1"], at(D, "06:00"))                                 # not on my route
    fake.message("Removed", ["Sva"], at(D, "06:00"), deleted=True)
    fake.message("Not for travellers", ["Sva"], at(D, "06:00"), informed=False)
    fake.message("Sundsvall line", ["Gä"], at(D, "06:00"), county=21)                     # other county
    app.sig("Storvreta")
    app.name_of(["Tp", "Öb"])
    d = app.disruptions_for({"Tp", "Öb", "Sva", "U"}, NOW)
    assert [x["header"] for x in d] == ["Signalfel"]
    assert d[0]["description"] == "Tågen kan bli försenade." and d[0]["updated"] == "06:30"


def test_disruptions_newest_first_capped_and_cached(make_app, fake):
    app = make_app()
    for i in range(5):
        fake.message(f"m{i}", ["Sva"], at(D, "06:00"), updated=at(D, f"06:0{i}"))
    app.sig("Storvreta")
    d = app.disruptions_for({"Sva"}, NOW)
    assert [x["header"] for x in d] == ["m4", "m3", "m2"]
    calls = fake.calls
    app.disruptions_for({"Sva"}, NOW)
    assert fake.calls == calls                                     # served from the 2-minute cache


def test_disruptions_can_be_turned_off(make_app, fake):
    app = make_app(disruptions=False)
    fake.message("Signalfel", ["Sva"], at(D, "06:00"))
    app.sig("Storvreta")
    assert app.disruptions_for({"Sva"}, NOW) == []


def test_refresh_puts_disruptions_in_state_and_sensor(make_app, fake, monkeypatch):
    app = make_app()
    fake.train(8000, D, SOUTH, actual={"Gä": 6, "Sk": 7, "Äk": 7, "Tp": 8}, est={"Sva": 9})   # my train is hit
    fake.message("Signalfel mellan Tierp och Storvreta", ["Tp", "Sva"], at(D, "06:40"))
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(NOW)
    assert app.state["trips"]["morning"]["disruptions"][0]["header"] == "Signalfel mellan Tierp och Storvreta"
    m = sent["morning"]
    assert m["disruption"] == "Signalfel mellan Tierp och Storvreta" and len(m["disruptions"]) == 1
    assert sent["to_uppsala"]["disruption"] is None                      # trips not running today stay empty


def test_traffic_message_errors_do_not_break_refresh(make_app, fake, monkeypatch):
    app = make_app()
    fake.train(8000, D, SOUTH)

    def boom(*a):
        raise OSError("TrainMessage down")
    monkeypatch.setattr(app, "train_messages", boom)
    app.refresh(NOW)
    st = app.state["trips"]["morning"]
    assert st["error"] is None and st["trains"] and st["disruptions"] == []


# ---------------------------------------------------------------- track changes

def test_track_change_is_detected(make_app):
    app = make_app()
    x = lambda track, note="": [{"id": "8000", "track": track, "note": note}]
    a = x("3")
    app.mark_tracks(D, a)
    assert a[0]["track_changed"] is False and a[0]["previous_track"] is None
    b = x("1")
    app.mark_tracks(D, b)
    assert b[0]["track_changed"] is True and b[0]["previous_track"] == "3"
    c = x("1")
    app.mark_tracks(D + timedelta(days=1), c)                      # a new day starts fresh
    assert c[0]["track_changed"] is False


def test_trafikverket_track_change_note_counts(make_app):
    app = make_app()
    x = [{"id": "8000", "track": "2", "note": "Spårändrat"}]
    app.mark_tracks(D, x)
    assert x[0]["track_changed"] is True and x[0]["previous_track"] is None


# ---------------------------------------------------------------- prediction accuracy

def test_accuracy_compares_early_estimate_with_outcome(make_app, fake):
    app = make_app()
    fake.train(8000, D, SOUTH, actual={"Gä": 2, "Tp": 3})          # 4 stops before Storvreta, Trafikverket: on time
    app.refresh(NOW)
    assert app.load_hist()["_pending"]["morning"][f"{D}:8000"]["pred"] == 5
    fake.ann.clear()
    fake.train(8000, D, SOUTH, actual={"Gä": 2, "Tp": 3, "Öb": 4, "Vhm": 5, "Sko": 5, "Sva": 6})
    app.refresh(at(D, "07:27"))
    acc = app.load_hist()["_accuracy"]["morning"][f"{D}:8000"]
    assert (acc["pred"], acc["tv"], acc["final"]) == (5, 0, 6)
    a = app.state["trips"]["morning"]["accuracy"]
    assert {k: a[k] for k in ("trips", "days", "app_within_2", "tv_within_2", "app_avg_error", "tv_avg_error")} == \
        {"trips": 1, "days": 30, "app_within_2": 100, "tv_within_2": 0, "app_avg_error": 1.0, "tv_avg_error": 6.0}


def test_no_estimate_recorded_when_close_or_cancelled(make_app, fake):
    app = make_app()
    fake.train(8000, D, SOUTH, actual={"Tp": 3, "Öb": 3, "Vhm": 3, "Sko": 3})   # 1 stop away: not "early"
    app.refresh(at(D, "07:18"))
    assert "morning" not in app.load_hist().get("_pending", {})
    app.note_prediction("morning", D, {"id": "8100", "delay": 0}, {"delay": 4, "method": "default", "stops_left": 3})
    app.settle_predictions("morning", D, [{"id": "8100", "departed": True, "status": "cancelled", "delay": 0}])
    assert "morning" not in app.load_hist().get("_accuracy", {})


def test_accuracy_window_and_empty(make_app):
    app = make_app()
    assert app.accuracy("morning", D)["trips"] == 0
    h = {"_accuracy": {"morning": {
        "old": {"date": str(D - timedelta(days=40)), "pred": 9, "tv": 9, "final": 0},
        "a": {"date": str(D), "pred": 4, "tv": 0, "final": 5},
        "b": {"date": str(D), "pred": 2, "tv": 2, "final": 7}}}}
    app.save_hist(h)
    a = app.accuracy("morning", D)
    assert a["trips"] == 2 and a["app_within_2"] == 50 and a["tv_within_2"] == 0
    assert a["app_avg_error"] == 3.0 and a["tv_avg_error"] == 5.0


# ---------------------------------------------------------------- language and limits

def test_swedish_texts(make_app, fake):
    app = make_app(language="sv")
    assert [t["label"] for t in app.WORK_TRIPS] == ["Morgon", "Kväll"]
    assert app.WORK_TRIPS[0]["sub"] == "mot Uppsala C"
    assert [t["label"] for t in app.OFF_TRIPS] == ["Mot Uppsala", "Mot Gävle"]
    assert app.day_name("Christmas Eve") == "Julafton" and app.day_name("Saturday") == "Lördag"
    fake.train(8000, D, SOUTH, actual={"Gä": 2, "Sk": 2, "Äk": 3, "Tp": 3})
    r = app.route_for("8000", D, app.WORK_TRIPS[0])
    assert r["position"]["label"] == "Mellan Tierp och Örbyhus"
    assert r["position"]["sub"] == "4 stationer före Storvreta"
    assert app.T("stops_before", n=1, x="Storvreta") == "1 station före Storvreta"


def test_unknown_language_falls_back_to_english(make_app):
    app = make_app(language="de")
    assert app.LANG == "en" and app.WORK_TRIPS[0]["label"] == "Morning"


def test_learned_trips_limit_is_configurable(make_app):
    assert make_app().MAX_TRIPS == 1000
    app = make_app(learned_trips_max=3)
    for i in range(5):
        app.save_trip("morning", {"id": "8000", "date": f"2026-11-1{i}", "final": 1, "up": {"Tp": [1, 4]}})
    assert len(app.trips_learned("morning")) == 3


# ---------------------------------------------------------------- MQTT

class FakeBroker:
    """A tiny MQTT 3.1.1 broker that records CONNECT and PUBLISH packets."""

    def __init__(self, refuse=False):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen()
        self.port = self.srv.getsockname()[1]
        self.connects, self.publishes, self.refuse = [], [], refuse
        threading.Thread(target=self._serve, daemon=True).start()

    def _read(self, c):
        h = c.recv(1)
        if not h:
            return None, b""
        n, mul = 0, 1
        while True:
            b = c.recv(1)[0]
            n += (b & 127) * mul
            mul *= 128
            if not b & 128:
                break
        body = b""
        while len(body) < n:
            body += c.recv(n - len(body))
        return h[0], body

    def _serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            with c:
                while True:
                    t, body = self._read(c)
                    if t is None or t == 0xE0:
                        break
                    if t == 0x10:
                        flags, rest = body[7], body[10:]
                        fields = []
                        while rest:
                            ln = struct.unpack("!H", rest[:2])[0]
                            fields.append(rest[2:2 + ln].decode())
                            rest = rest[2 + ln:]
                        self.connects.append({"flags": flags, "fields": fields, "proto": body[2:6]})
                        c.sendall(bytes([0x20, 2, 0, 5 if self.refuse else 0]))
                    elif t & 0xF0 == 0x30:
                        ln = struct.unpack("!H", body[:2])[0]
                        self.publishes.append({"topic": body[2:2 + ln].decode(), "payload": body[2 + ln:].decode(),
                                               "retain": bool(t & 1)})

    def by_topic(self, expect=0, timeout=3.0):
        """Messages by topic, waiting until at least `expect` have arrived (the broker runs on its own thread)."""
        import time
        end = time.time() + timeout
        while len(self.publishes) < expect and time.time() < end:
            time.sleep(0.01)
        return {p["topic"]: p for p in self.publishes}


def test_mqtt_publishes_discovery_state_and_attributes(make_app, monkeypatch):
    broker = FakeBroker()
    app = make_app(mqtt=True, mqtt_host="127.0.0.1", mqtt_port=broker.port, mqtt_username="mt", mqtt_password="pw")
    deleted = []
    monkeypatch.setattr(app, "_core", lambda method, path, body=None: deleted.append((method, path)))
    f = {"status": "delayed", "planned": "07:20", "expected": "07:26", "delay": 6, "to": "Uppsala C", "track": "3",
         "track_changed": True, "previous_track": "1", "likely_late": False, "prediction": None}
    app.publish(app.WORK_TRIPS[0], f)
    assert deleted == [("DELETE", "states/sensor.morning_train")]          # old REST sensor removed first
    c = broker.connects[0]
    assert c["proto"] == b"MQTT" and c["fields"][1:] == ["mt", "pw"] and c["flags"] & 0xC0 == 0xC0
    t = broker.by_topic(expect=3)
    cfg = json.loads(t["homeassistant/sensor/morning_train/morning/config"]["payload"])
    assert cfg["availability_topic"] == "morning_train/morning/availability"
    assert t["morning_train/morning/availability"]["payload"] == "online"
    assert cfg["unique_id"] == "morning_train_morning" and cfg["default_entity_id"] == "sensor.morning_train"
    assert cfg["state_topic"] == cfg["json_attributes_topic"] == "morning_train/morning/state"   # one message
    assert cfg["device"]["identifiers"] == ["morning_train"]
    msg = json.loads(t["morning_train/morning/state"]["payload"])
    assert msg["state"] == "delayed" and t["morning_train/morning/state"]["retain"]
    attrs = msg["attributes"]
    assert attrs["delay_minutes"] == 6 and attrs["track_changed"] is True and attrs["previous_track"] == "1"
    broker.publishes.clear()
    app.publish(app.WORK_TRIPS[0], f)                                      # config only sent once per start
    assert set(broker.by_topic(expect=2)) == {"morning_train/morning/availability", "morning_train/morning/state"}
    assert len(deleted) == 1


def test_mqtt_falls_back_to_rest_until_an_entity_exists(make_app, monkeypatch):
    app = make_app(mqtt=True, mqtt_host="127.0.0.1", mqtt_port=1)        # nothing listens on port 1
    calls = []
    monkeypatch.setattr(app, "_core", lambda method, path, body=None: calls.append((method, path)))
    app.publish(app.WORK_TRIPS[0], None)
    assert ("POST", "states/sensor.morning_train") in calls               # sensor still exists via REST
    app._mqtt["configured"].add("morning")
    calls.clear()
    app.publish(app.WORK_TRIPS[0], None)
    assert calls == []                                                     # no duplicate REST sensor


def test_mqtt_refused_connection_is_reported(make_app):
    broker = FakeBroker(refuse=True)
    app = make_app()
    with pytest.raises(OSError, match="refused"):
        app.mqtt_publish({"host": "127.0.0.1", "port": broker.port}, [("t", "x", False)])


def test_mqtt_broker_from_home_assistant(make_app, monkeypatch):
    app = make_app(mqtt=True)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, *a): return json.dumps({"data": {"host": "core-mosquitto", "port": 1883, "username": "addons",
                                                         "password": "secret", "ssl": False}}).encode()
    seen = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: seen.append(req.full_url) or R())
    b = app.mqtt_broker()
    assert seen == ["http://supervisor/services/mqtt"]
    assert b == {"host": "core-mosquitto", "port": 1883, "username": "addons", "password": "secret", "ssl": False}


def test_remaining_length_encoding(make_app):
    app = make_app()
    assert app._mqtt_len(0) == b"\x00" and app._mqtt_len(127) == b"\x7f"
    assert app._mqtt_len(128) == b"\x80\x01" and app._mqtt_len(16383) == b"\xff\x7f"
    assert app._mqtt_len(2097151) == b"\xff\xff\x7f"


# ---------------------------------------------------------------- manifest

def test_manifest_options_match_schema():
    cfg = yaml.safe_load(open(os.path.join(ADDON, "config.yaml")))
    assert set(cfg["options"]) <= set(cfg["schema"])
    required = {k for k, v in cfg["schema"].items() if not str(v).endswith("?")}
    assert required <= set(cfg["options"])
    assert cfg["services"] == ["mqtt:want"] and cfg["options"]["mqtt"] is False
    assert cfg["version"].count(".") == 2


# ---------------------------------------------------------------- the page

@pytest.fixture
def page_with(browser):
    def _open(data):
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/api/status", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(data)))
        page.route("http://test/", lambda r: r.fulfill(status=200, content_type="text/html", body=open(_index()).read()))
        page.goto("http://test/")
        page.wait_for_timeout(300)
        text = page.inner_text("main")
        page.close()
        return text, errors
    return _open


def _status(url):
    return json.load(urllib.request.urlopen(url + "/api/status"))


def test_page_shows_disruption_track_change_and_accuracy(server, page_with):
    app, url = server
    d = _status(url)
    m = d["trips"]["morning"]
    m["disruptions"] = [{"header": "Signalfel", "description": "Tågen kan bli försenade.", "updated": "06:40",
                         "expected_end": "08:30", "start": "06:30", "id": "e1"}]
    m["focus"].update(track="1", track_changed=True, previous_track="3")
    m["accuracy"] = {"trips": 10, "days": 30, "app_within_2": 80, "tv_within_2": 50, "app_avg_error": 1.2, "tv_avg_error": 3.4}
    text, errors = page_with(d)
    assert errors == []
    assert "Traffic disruption" in text and "Signalfel" in text and "Expected to clear 08:30" in text
    assert "Track changed: track 1" in text and "was 3" in text
    assert "Prediction accuracy" in text and "80%" in text and "50%" in text


def test_page_in_swedish(server, page_with):
    app, url = server
    d = _status(url)
    d["lang"] = "sv"
    d["trips"]["morning"]["accuracy"] = {"trips": 0, "days": 30}
    text, errors = page_with(d)
    assert errors == []
    assert "Troligen ~5 min sen" in text and "Var är tåget?" in text and "Alla avgångar" in text
    assert "Trafikverket säger fortfarande i tid" in text and "Träffsäkerhet" in text and "Inte mätt än" in text
    assert "Likely" not in text and "Where is the train" not in text


def test_page_without_new_fields_still_renders(server, page_with):
    """A page talking to an older backend (no lang, disruptions or accuracy) must not break."""
    app, url = server
    d = _status(url)
    d.pop("lang", None)
    for m in d["trips"].values():
        m.pop("disruptions", None)
        m.pop("accuracy", None)
    text, errors = page_with(d)
    assert errors == [] and "Likely ~5 min late" in text


# ---------------------------------------------------------------- OperativeEvent details (1.6.1)

def test_stale_ongoing_events_are_dropped(make_app, fake):
    """Trafikverket keeps some events at EventState 1 long after they ended."""
    app = make_app()
    fake.message("Old fault", ["Sva"], at(D, "01:00"), expected_end=at(D, "02:00"))                  # ended 5 h ago
    fake.message("Overran, updated", ["Sva"], at(D, "01:00"), expected_end=at(D, "02:00"), updated=at(D, "06:00"))
    fake.message("Open-ended", ["Sva"], at(D, "01:00"))                                               # no end at all
    fake.message("Finished", ["Sva"], at(D, "01:00"), end=at(D, "05:00"))                             # published end
    app.sig("Storvreta")
    assert sorted(x["header"] for x in app.disruptions_for({"Sva"}, NOW)) == ["Open-ended", "Overran, updated"]


def test_event_matches_on_its_section_and_falls_back_to_event_type(make_app, fake):
    app = make_app()
    fake.message("", [], at(D, "06:00"), section=("Tp", "Sva"))          # no public text, matched by its section
    app.sig("Storvreta")
    d = app.disruptions_for({"Sva"}, NOW)
    assert d[0]["header"] == "Signalfel" and d[0]["description"] == ""


def test_newest_public_message_is_shown(make_app, fake):
    app = make_app()
    fake.message("Signalfel", ["Sva"], at(D, "06:00"), desc="Först", expected_end=at(D, "09:00"))
    newer = dict(fake.messages[0]["TrafficImpact"][0], PublicMessage={
        "Header": "Signalfel, uppdaterat", "Description": "Sedan", "ModifiedDateTime": at(D, "06:40").isoformat()})
    fake.messages[0]["TrafficImpact"].append(newer)
    app.sig("Storvreta")
    d = app.disruptions_for({"Sva"}, NOW)[0]
    assert (d["header"], d["description"], d["expected_end"], d["updated"]) == ("Signalfel, uppdaterat", "Sedan", "09:00", "06:40")


def test_ended_event_state_is_ignored(make_app, fake):
    app = make_app()
    fake.message("Over", ["Sva"], at(D, "06:00"), state=0)
    app.sig("Storvreta")
    assert app.disruptions_for({"Sva"}, NOW) == []


def test_trafikverket_error_text_reaches_the_log(make_app, monkeypatch):
    import io
    app = make_app()
    body = b'{ "RESPONSE":{"RESULT":[{ "ERROR":{"SOURCE":"Request","MESSAGE":"ObjectType \'TrainMessage\' does not exists."}}]}}'

    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(body))
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    q = _original_query(app)
    with pytest.raises(app.TrafikverketError, match="HTTP 400: ObjectType 'TrainMessage' does not exists"):
        q("<REQUEST/>")


def test_error_inside_an_ok_answer_is_raised(make_app, monkeypatch):
    app = make_app()

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, *a): return b'{"RESPONSE":{"RESULT":[{"ERROR":{"MESSAGE":"Invalid query attribute X"}}]}}'
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: R())
    with pytest.raises(app.TrafikverketError, match="Invalid query attribute X"):
        _original_query(app)("<REQUEST/>")


def _original_query(app):
    """make_app swaps query() for the fake; rebuild the real one from the module source for these two tests."""
    import types
    src = open(os.path.join(ADDON, "app.py")).read()
    start, end = src.index("def query(xml):"), src.index("def sig(name):")
    ns = dict(app.__dict__)
    exec(compile(src[start:end], "app.py", "exec"), ns)
    return types.FunctionType(ns["query"].__code__, ns)


def test_warning_disappears_soon_after_its_expected_end(make_app, fake):
    """Real case, 3 Dec 2026: an Arlanda power fault expected fixed at 04:00 must not still warn a morning commuter."""
    app = make_app()
    fake.message("Gävle-Arlanda-Stockholm", ["Sva", "U"], at(D, "02:00") - timedelta(days=1), expected_end=at(D, "04:00"),
                 updated=at(D, "03:00") - timedelta(days=1))
    app.sig("Storvreta")
    assert [x["header"] for x in app.disruptions_for({"Sva"}, at(D, "04:20"))] == ["Gävle-Arlanda-Stockholm"]
    app._msg_cache["key"] = None
    assert app.disruptions_for({"Sva"}, at(D, "04:31")) == []


def test_mqtt_logs_first_publish_and_missing_broker(make_app, monkeypatch, capsys):
    broker = FakeBroker()
    app = make_app(mqtt=True, mqtt_host="127.0.0.1", mqtt_port=broker.port)
    monkeypatch.setattr(app, "_core", lambda *a, **k: None)
    f = {"status": "on_time", "planned": "07:20", "expected": "07:20", "delay": 0, "to": "Uppsala C", "track": "3",
         "likely_late": False, "prediction": None}
    app.publish(app.WORK_TRIPS[0], f)
    app.publish(app.WORK_TRIPS[0], f)
    out = capsys.readouterr().out
    assert out.count("MQTT: sensor.morning_train published to 127.0.0.1:") == 1
    app2 = make_app(mqtt=True)
    monkeypatch.setattr(app2, "mqtt_broker", lambda: None)
    monkeypatch.setattr(app2, "_core", lambda *a, **k: None)
    app2.publish(app2.WORK_TRIPS[0], f)
    app2.publish(app2.WORK_TRIPS[0], f)
    assert capsys.readouterr().out.count("MQTT: no broker found") == 1

"""Tests for 1.7.0: weather and leaf fall, relevant disruptions, off-day sensors, monthly report."""
import json
import urllib.error
from datetime import date, timedelta

from conftest import SOUTH, at
from test_app import D, NOW, server, browser  # noqa: F401  (shared fixtures)
from test_disruptions_and_mqtt import FakeBroker, page_with, _status  # noqa: F401

SNOWY = dict(air_temperature=-3.0, precipitation_amount_mean=0.8, symbol_code=26)


# ---------------------------------------------------------------- weather flags

def test_weather_flags(make_app):
    app = make_app()
    dec, octo = date(2026, 12, 3), date(2026, 10, 7)
    assert app.weather_flags(dec, -3, 5, 0.0, 80, 26) == ["snow"]                 # snowfall symbol
    assert app.weather_flags(dec, 0.2, 5, 0.5, 95, 18) == ["snow"]                # wet and freezing
    assert app.weather_flags(dec, 4, 5, 0.5, 95, 18) == []                        # just rain, outside leaf season
    assert app.weather_flags(octo, 8, 5, 0.3, 85, 18) == ["leaves"]               # leaf season and wet rails
    assert app.weather_flags(octo, 8, 12, 0.0, 60, 3) == ["leaves"]               # leaf season and wind
    assert app.weather_flags(octo, 12, 4, 0.0, 70, 1) == []                       # leaf season but dry and calm
    assert app.weather_flags(dec, -14, 3, 0.0, 70, 1) == ["cold"]
    assert app.weather_flags(dec, 3, 18, 0.0, 70, 3) == ["wind"]
    assert app.weather_flags(dec, 6, 5, 3.0, 99, 20) == ["rain"]
    assert app.weather_flags(dec, 5, None, None, None, None) == []                 # missing values are fine
    assert app.weather_flags(date(2026, 9, 1), 10, 4, 1.0, 95, 18) == ["leaves"]   # week 36 starts the season
    assert app.weather_flags(date(2026, 11, 16), 3, 4, 1.0, 95, 18) == []          # week 47 is after it


# ---------------------------------------------------------------- SMHI forecast

def test_forecast_uses_station_coordinates_drops_missing_values_and_caches(make_app, fake):
    app = make_app()
    fake.hour(at(D, "07:00"), air_temperature=9999, wind_speed=4.0)
    rows = app.forecast()
    assert len(fake.weather_urls) == 1 and "/lon/17.75/lat/60.75/" in fake.weather_urls[0]   # Storvreta in the fake
    assert "snow1g/version/1/geotype/point" in fake.weather_urls[0]
    assert "air_temperature" not in rows[0][1] and rows[0][1]["wind_speed"] == 4.0
    app.forecast()
    assert len(fake.weather_urls) == 1                                    # cached for 30 minutes


def test_forecast_failure_is_logged_once_and_harmless(make_app, fake, capsys):
    app = make_app()
    fake.weather_fail = True
    assert app.forecast() == [] and app.conditions(at(D, "07:20")) is None
    app._wx["at"] = 0
    app.forecast()
    assert capsys.readouterr().out.count("SMHI weather failed") == 1
    fake.weather_fail = False
    fake.hour(at(D, "07:00"))
    app._wx["at"] = 0
    assert app.forecast() and "working again" in capsys.readouterr().out


def test_weather_can_be_turned_off(make_app, fake):
    app = make_app(weather=False)
    fake.hour(at(D, "07:00"))
    assert app.forecast() == [] and fake.weather_urls == []


def test_conditions_picks_the_nearest_hour(make_app, fake):
    app = make_app()
    fake.hour(at(D, "06:00"))
    fake.hour(at(D, "07:00"), **SNOWY)
    fake.hour(at(D, "08:00"))
    c = app.conditions(at(D, "07:20"))
    assert c["time"] == "07:00" and c["flags"] == ["snow"] and c["temp"] == -3.0
    assert app.conditions(at(D, "15:00")) is None                         # nothing within 3 hours


def test_weather_is_logged_and_attached_to_learned_trips(make_app, fake):
    app = make_app()
    fake.hour(at(D, "07:00"), **SNOWY)
    fake.hour(at(D, "08:00"))
    app.forecast()
    assert app.weather_at(at(D, "07:20")) == ["snow"]
    assert app.weather_at(at(D, "07:40")) == []                           # nearest hour is 08:00
    assert app.weather_at(at(D, "12:00")) is None
    fake.train(8000, D, SOUTH, actual={"Tp": 4, "Sva": 6, "U": 6})
    order, stops = app.route_raw("8000", D)
    assert app.trip_record(order, stops, "Sva", "8000", D)["wx"] == ["snow"]


def test_backfilled_trips_get_weather_from_the_log(make_app, fake):
    app = make_app()
    y = D - timedelta(days=1)
    fake.hour(at(y, "07:00"), **SNOWY)
    app.forecast()                                    # the log was filled while yesterday's trips were coming up
    fake.train(8000, y, SOUTH, actual={"Tp": 4, "Sva": 6, "U": 6})
    app.backfill(D, days=1, pause=0)
    assert [r["wx"] for r in app.trips_learned("morning")] == [["snow"]]


# ---------------------------------------------------------------- learning the effect of weather

def _trips(app, n, final, wx, start=0):
    for i in range(n):
        rec = {"id": "8000", "date": (D - timedelta(days=start + i + 1)).isoformat(), "final": final,
               "up": {"Tp": [max(0, final - 2), 3]}}
        if wx is not None:
            rec["wx"] = wx
        app.save_trip("morning", rec)


def test_weather_effect_needs_enough_trips_in_both_kinds_of_weather(make_app):
    app = make_app()
    _trips(app, 4, 1, [])
    _trips(app, 3, 8, ["snow"], start=10)
    e = app.weather_effect(app.trips_learned("morning"), ["snow"])
    assert e == {"condition": "snow", "samples": 3, "needed": 4, "extra": None, "typical": None, "range": None}
    _trips(app, 1, 8, ["snow"], start=20)
    _trips(app, 3, 2, None, start=30)                 # trips from before 1.7 (no weather) are ignored
    e = app.weather_effect(app.trips_learned("morning"), ["snow"])
    assert e["extra"] == 7 and e["typical"] == 8 and e["samples"] == 4


def test_weather_effect_picks_the_strongest_condition(make_app):
    app = make_app()
    _trips(app, 4, 0, [])
    _trips(app, 4, 3, ["leaves"], start=10)
    _trips(app, 4, 9, ["snow"], start=20)
    assert app.weather_effect(app.trips_learned("morning"), ["leaves", "snow"])["condition"] == "snow"
    assert app.weather_effect(app.trips_learned("morning"), ["wind"])["extra"] is None


def test_predict_uses_trips_in_the_same_weather_first(make_app):
    app = make_app()
    recs = [{"id": "1", "final": 2, "up": {"Tp": [2, 3]}, "wx": []} for _ in range(6)]
    recs += [{"id": "1", "final": 9, "up": {"Tp": [2, 3]}, "wx": ["snow"]} for _ in range(4)]
    p = app.predict("morning", "1", "Tp", 2, 3, recs=recs, flags=["snow"])
    assert p["method"] == "weather" and p["condition"] == "snow" and p["delay"] == 9
    assert app.predict("morning", "1", "Tp", 2, 3, recs=recs)["method"] == "same_train"


def test_weather_outlook_warns_before_the_train_has_started(make_app, fake, monkeypatch):
    app = make_app()
    _trips(app, 4, 0, [])
    _trips(app, 5, 7, ["snow"], start=10)
    fake.hour(at(D, "07:00"), **SNOWY)
    fake.train(8000, D, SOUTH)                         # not started, Trafikverket says on time
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(at(D, "06:10"))
    m = sent["morning"]
    assert m["likely_late"] is True and m["predicted_delay_minutes"] == 7 and m["predicted_expected"] == "07:27"
    assert m["prediction_method"] == "outlook" and m["prediction_basis"] == "Snow: trains here usually end up +7 min (5 trips)"
    assert m["weather_conditions"] == ["snow"] and m["weather_extra_minutes"] == 7 and m["weather"]["temp"] == -3.0
    pend = list(app.load_hist()["_pending"]["morning"].values())               # outlooks count in accuracy (1.9.0)
    assert [(x["method"], x["pred"], x["tv"]) for x in pend] == [("outlook", 7, 0)]


def test_no_outlook_while_still_learning(make_app, fake):
    app = make_app()
    _trips(app, 2, 7, ["snow"])
    fake.hour(at(D, "07:00"), **SNOWY)
    fake.train(8000, D, SOUTH)
    app.refresh(at(D, "06:10"))
    s = app.state["trips"]["morning"]
    f = app.focus(s["trains"], at(D, "06:10"))
    assert f["prediction"] is None and f["likely_late"] is False
    assert s["weather"]["effect"]["samples"] == 2 and s["weather"]["effect"]["extra"] is None


def test_swedish_outlook_text(make_app, fake, monkeypatch):
    app = make_app(language="sv")
    _trips(app, 4, 0, [])
    _trips(app, 4, 5, ["leaves"], start=10)
    fake.hour(at(date(2026, 10, 7), "07:00"), air_temperature=8.0, precipitation_amount_mean=0.4, symbol_code=18)
    fake.train(8000, date(2026, 10, 7), SOUTH)
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(at(date(2026, 10, 7), "06:10"))
    assert sent["morning"]["prediction_basis"] == "Lövhalka: tågen här brukar bli +5 min (4 resor)"


# ---------------------------------------------------------------- relevant disruptions

def _late_train(fake, day=D):
    fake.train(8000, day, SOUTH, actual={"Gä": 6, "Sk": 7, "Äk": 7, "Tp": 8}, est={"Sva": 9})


def test_disruption_not_hitting_my_trains_is_only_nearby_info(make_app, fake, monkeypatch):
    """The real Arlanda case: Trafikverket marks Storvreta as affected, but the trains run on time."""
    app = make_app()
    fake.train(8000, D, SOUTH)
    fake.message("Gävle-Arlanda-Stockholm", ["Sva", "U"], at(D, "04:00") - timedelta(days=1),
                 expected_end=at(D, "04:00") + timedelta(days=1), desc="Tåg mot Stockholm går inte via Arlanda.")
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(NOW)
    s = app.state["trips"]["morning"]
    assert s["disruptions"] == [] and [d["header"] for d in s["nearby"]] == ["Gävle-Arlanda-Stockholm"]
    assert sent["morning"]["disruption"] is None
    assert sent["morning"]["nearby_disruptions"] == ["Gävle-Arlanda-Stockholm"]
    assert not any(k.startswith("_") for k in s["nearby"][0])


def test_disruption_counts_when_my_trains_are_hit(make_app, fake):
    app = make_app()
    _late_train(fake)
    fake.message("Signalfel", ["Tp", "Sva"], at(D, "06:40"))
    app.refresh(NOW)
    s = app.state["trips"]["morning"]
    assert [d["header"] for d in s["disruptions"]] == ["Signalfel"] and s["nearby"] == []


def test_cancelled_train_and_planned_works_later_in_the_window(make_app, fake):
    app = make_app(usual_departure="07:20")
    fake.train(8000, D, SOUTH, canceled=True)
    fake.message("Banarbete Storvreta–Uppsala", ["Sva", "U"], at(D, "07:15"), expected_end=at(D, "09:00"))
    app.refresh(NOW)                                     # 07:05: works start in ten minutes
    assert [d["header"] for d in app.state["trips"]["morning"]["disruptions"]] == ["Banarbete Storvreta–Uppsala"]


def test_event_ending_before_the_rest_of_my_window_is_nearby(make_app, fake):
    app = make_app()
    _late_train(fake)
    fake.message("Ended", ["Sva"], at(D, "05:00"), expected_end=at(D, "07:00"), updated=at(D, "07:04"))
    app.refresh(NOW)
    s = app.state["trips"]["morning"]
    assert s["disruptions"] == [] and [d["header"] for d in s["nearby"]] == ["Ended"]


def test_split_after_the_window_has_ended(make_app):
    app = make_app()
    tr = app.WORK_TRIPS[0]
    d = [{"header": "x", "_from": at(D, "06:00").isoformat(), "_to": None}]
    late = [{"planned": "07:50", "departed": False, "status": "delayed"}]
    assert app.split_disruptions(d, tr, late, at(D, "07:55"))[0] == [{"header": "x"}]
    assert app.split_disruptions(d, tr, late, at(D, "08:05")) == ([], [{"header": "x"}])


# ---------------------------------------------------------------- off-day sensors

def test_trips_not_running_today_are_unavailable(make_app, monkeypatch):
    app = make_app()
    bodies = {}
    monkeypatch.setattr(app, "_core", lambda method, path, body=None: bodies.__setitem__(path, body))
    app.publish(app.OFF_TRIPS[0], None, running=False)
    app.publish(app.WORK_TRIPS[0], None)
    assert bodies["states/sensor.to_uppsala_train"]["state"] == "unavailable"
    assert bodies["states/sensor.morning_train"]["state"] == "no_service"


def test_mqtt_marks_off_day_trips_offline(make_app, monkeypatch):
    broker = FakeBroker()
    app = make_app(mqtt=True, mqtt_host="127.0.0.1", mqtt_port=broker.port)
    monkeypatch.setattr(app, "_core", lambda *a, **k: None)
    app.publish(app.OFF_TRIPS[0], None, running=False)
    t = broker.by_topic(expect=3)
    assert t["morning_train/to_uppsala/availability"]["payload"] == "offline"
    assert json.loads(t["morning_train/to_uppsala/state"]["payload"]) == {"state": "no_service", "attributes": {}}


def test_mqtt_state_is_sent_before_online(make_app):
    """Found end to end: "online" first made Home Assistant show Friday's retained delay on Monday morning."""
    app = make_app(mqtt=True)
    msgs = app.mqtt_messages(app.WORK_TRIPS[0], "on_time", {"planned": "07:20"}, True)
    topics = [m[0] for m in msgs]
    assert topics.index("morning_train/morning/state") < topics.index("morning_train/morning/availability")
    off = app.mqtt_messages(app.WORK_TRIPS[0], "unavailable", {}, False, running=False)
    assert [m[0] for m in off][-2:] == ["morning_train/morning/state", "morning_train/morning/availability"]


def test_refresh_publishes_weekday_trips_as_unavailable_at_weekends(make_app, fake, monkeypatch):
    app = make_app()
    calls = []
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: calls.append((tr["key"], running)))
    app.refresh(at(date(2026, 11, 28), "10:00"))                            # a Saturday
    assert ("morning", False) in calls and ("evening", False) in calls and ("to_uppsala", True) in calls


# ---------------------------------------------------------------- monthly report

def _day(app, d, rows):
    """rows: [(planned, delay, status)]"""
    with app.HIST_LOCK:
        h = app.load_hist()
        h.setdefault("morning", {})[d.isoformat()] = {
            str(i): {"planned": p, "delay": dl, "status": st} for i, (p, dl, st) in enumerate(rows)}
        app.save_hist(h)


def test_monthly_report_for_usual_departures(make_app):
    app = make_app()
    for i in range(1, 11):                      # 1-10 November
        late = i in (3, 7)
        _day(app, date(2026, 11, i), [("06:42", 6 if late else 0, "delayed" if late else "on_time"),
                                      ("07:12", 0, "cancelled" if i == 5 else "on_time"),
                                      ("07:42", 9, "delayed")])
    _day(app, date(2026, 12, 1), [("06:42", 0, "on_time"), ("07:12", 3, "delayed")])
    _day(app, date(2026, 12, 3), [("06:42", 15, "delayed")])              # today: not finished, left out
    rep = app.monthly_report("morning", "06:42, 07:12", date(2026, 12, 3))
    assert [r["month"] for r in rep] == ["2026-12", "2026-11"] and rep[1]["label"] == "November 2026"
    nov = rep[1]
    assert nov["scope"] == "usual" and nov["all"]["trips"] == 20             # 07:42 is not a usual departure
    assert nov["all"] == {"trips": 20, "on_time_pct": 85, "avg_delay": 0.6, "cancelled": 1, "max_delay": 6}
    a, b = nov["departures"]
    assert a["planned"] == "06:42" and a["on_time_pct"] == 80 and a["avg_delay"] == 1.2
    assert b["planned"] == "07:12" and b["cancelled"] == 1 and b["on_time_pct"] == 90
    assert rep[0]["all"]["trips"] == 2 and rep[0]["all"]["on_time_pct"] == 50


def test_monthly_report_without_usual_departures_covers_all_trains(make_app):
    app = make_app(language="sv")
    _day(app, date(2026, 11, 2), [("06:42", 0, "on_time"), ("07:42", 4, "delayed")])
    rep = app.monthly_report("morning", "", date(2026, 12, 3))
    assert rep[0]["scope"] == "all" and rep[0]["all"]["on_time_pct"] == 50 and rep[0]["departures"] == []
    assert rep[0]["label"] == "November 2026"
    assert app.month_label("2026-03") == "Mars 2026"


def test_old_days_are_folded_into_monthly_totals(make_app):
    app = make_app()
    start = date(2026, 8, 1)
    for i in range(70):
        app.record(start + timedelta(days=i), "morning", [{"id": "1", "planned": "06:42", "delay": 5, "status": "delayed"}])
    h = app.load_hist()
    assert len(h["morning"]) == 60 and sum(r["06:42"]["n"] for r in h["_months"]["morning"].values()) == 10
    rep = app.monthly_report("morning", "06:42", date(2026, 12, 3))
    assert sum(r["all"]["trips"] for r in rep) == 70                          # nothing lost or counted twice
    assert rep[-1]["month"] == "2026-08" and rep[-1]["all"]["trips"] == 31


def test_sensor_has_punctuality_for_the_month(make_app, fake, monkeypatch):
    app = make_app(usual_departure="07:20")
    _day(app, D - timedelta(days=1), [("07:20", 0, "on_time")])
    _day(app, D - timedelta(days=2), [("07:20", 4, "delayed")])
    fake.train(8000, D, SOUTH)
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(NOW)
    m = sent["morning"]
    assert m["punctuality_month"] == "November 2026" and m["punctuality_percent"] == 50
    assert m["punctuality_avg_delay"] == 2.0 and m["punctuality_trips"] == 2 and m["punctuality_cancelled"] == 0


# ---------------------------------------------------------------- the page

def test_page_shows_weather_outlook_nearby_info_and_report(server, page_with):
    app, url = server
    d = _status(url)
    m = d["trips"]["morning"]
    m["focus"].update(prediction={"delay": 7, "method": "outlook", "condition": "snow", "samples": 5, "range": [5, 9],
                                  "per_stop": None, "station": None, "observed": None, "stops_left": None,
                                  "expected": "07:27"}, likely_late=True, delay=0)
    m["weather"] = {"time": "07:00", "temp": -3.2, "wind": 4, "flags": ["snow"],
                    "effect": {"condition": "snow", "samples": 5, "needed": 4, "extra": 6, "typical": 7, "range": [5, 9]}}
    m["nearby"] = [{"header": "Gävle-Arlanda-Stockholm", "description": "Tåg går inte via Arlanda."}]
    m["report"] = [{"month": "2026-11", "label": "November 2026", "scope": "usual",
                    "all": {"trips": 20, "on_time_pct": 85, "avg_delay": 0.6, "cancelled": 1, "max_delay": 6},
                    "departures": [{"planned": "06:42", "trips": 10, "on_time_pct": 80, "avg_delay": 1.2, "cancelled": 0},
                                   {"planned": "07:12", "trips": 10, "on_time_pct": 90, "avg_delay": 0, "cancelled": 1}]},
                   {"month": "2026-10", "label": "October 2026", "scope": "usual",
                    "all": {"trips": 3, "on_time_pct": 100, "avg_delay": 0, "cancelled": 0}, "departures": []}]
    text, errors = page_with(d)
    assert errors == []
    assert "Likely ~7 min late" in text and "Weather warning: in snow this train usually ends up +7 min (5 trips)" in text
    assert "Snow" in text and "-3°" in text and "4 m/s" in text
    assert "In snow your trains are usually 6 min later than in calm weather (5 trips)" in text
    assert "Traffic info on the line, not affecting your trains right now (1)" in text
    assert "Monthly report · November 2026" in text and "85%" in text and "Your departures: 20 trips" in text
    assert "1 cancelled" in text and "06:42" in text and "October 2026" in text


def test_page_learning_text_in_swedish(server, page_with):
    app, url = server
    d = _status(url)
    d["lang"] = "sv"
    d["trips"]["morning"]["weather"] = {"time": "07:00", "temp": 9, "wind": 11, "flags": ["leaves"],
                                        "effect": {"condition": "leaves", "samples": 1, "needed": 4, "extra": None}}
    text, errors = page_with(d)
    assert errors == [] and "Lövhalka" in text and "Lär sig hur lövhalka påverkar dina tåg: 1 av 4 resor hittills." in text


# ---------------------------------------------------------------- hardening (1.7.1)

def test_one_malformed_train_does_not_hide_the_others(make_app, fake, capsys):
    app = make_app()
    fake.train(8000, D, SOUTH)
    q = fake.query

    def broken(xml):
        res = q(xml)
        if "TrainAnnouncement" in xml and 'name="ActivityType"' in xml:
            res = {"TrainAnnouncement": [{"AdvertisedTrainIdent": "9999", "ToLocation": 5}] + res["TrainAnnouncement"]}
        return res
    app.query = broken
    app.refresh(NOW)
    s = app.state["trips"]["morning"]
    assert s["error"] is None and "8000" in [x["id"] for x in s["trains"]]
    assert "skipped 1 train(s) with unexpected data" in capsys.readouterr().out


def test_unknown_station_gives_a_clear_message(make_app):
    app = make_app(to_station="Uppsala Centralstation")
    app.refresh(NOW)
    assert "no station called 'Uppsala Centralstation'" in app.state["trips"]["morning"]["error"]


def test_query_values_are_xml_escaped(make_app, fake):
    app = make_app()
    seen = []
    app.query = lambda xml: seen.append(xml) or {"TrainStation": []}
    try:
        app.sig('Ås & "Bro"/><X')
    except app.TrafikverketError:
        pass
    assert 'value="Ås &amp; &quot;Bro&quot;/&gt;&lt;X"' in seen[0]
    assert app.xa('a"b<c>&') == "a&quot;b&lt;c&gt;&amp;"


def test_damaged_history_is_kept_aside_and_the_app_starts_over(make_app, tmp_path, capsys):
    app = make_app()
    (tmp_path / "history.json").write_text('{"morning": {"2026-11-01": ')
    assert app.load_hist() == {}
    kept = list(tmp_path.glob("history.json.broken-*"))
    assert len(kept) == 1 and kept[0].read_text().startswith('{"morning"')
    assert "was damaged" in capsys.readouterr().out
    app.record(D, "morning", [{"id": "1", "planned": "07:20", "delay": 0, "status": "on_time"}])
    assert app.history_view("morning")[0]["status"] == "on_time"


def test_odd_entries_in_history_are_ignored(make_app, tmp_path):
    app = make_app()
    (tmp_path / "history.json").write_text(json.dumps({
        "morning": {"2026-11-01": [], "2026-11-02": {"1": {"planned": "07:20"}, "2": "x",
                                                      "3": {"planned": "07:20", "delay": 4, "status": "delayed"}},
                    "garbage": {}},
        "evening": [],
        "_trips": {"morning": {"a": {"final": "x"}, "b": {"id": "1", "date": "2026-11-02", "final": 3, "up": {"Tp": [1, 3]}}}},
        "_weather": {"2026-11-02T07": "snow", "2026-11-02T08": ["snow"]},
        "_months": {"morning": {"2026-01": {"07:20": {"n": "many"}}}}}))
    h = app.load_hist()
    assert h["morning"] == {"2026-11-02": {"3": {"planned": "07:20", "delay": 4, "status": "delayed"}}}
    assert "evening" not in h and list(h["_trips"]["morning"]) == ["b"]
    assert h["_weather"] == {"2026-11-02T08": ["snow"]} and h["_months"]["morning"]["2026-01"] == {}
    assert [r["status"] for r in app.history_view("morning")] == ["delayed"]
    for v in ([], None, 5, "x"):
        (tmp_path / "history.json").write_text(json.dumps(v))
        assert app.load_hist() == {}


def test_smhi_rows_with_odd_values_are_skipped(make_app, fake):
    app = make_app()
    fake.hour(at(D, "07:00"), air_temperature="cold", wind_speed=True)
    fake.hour(at(D, "08:00"))
    s0 = fake.smhi
    app.get_json = lambda url: (lambda d: {"timeSeries": [{"time": "nonsense", "data": {}}, {"time": 5}, "x"] + d["timeSeries"]})(s0(url))
    rows = app.forecast()
    assert len(rows) == 2 and "air_temperature" not in rows[0][1] and "wind_speed" not in rows[0][1]


# ---------------------------------------------------------------- the web server

def _get(url, path="", headers=None):
    import urllib.request
    req = urllib.request.Request(url.rstrip("/") + "/" + path, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_security_headers_and_no_server_banner(server):
    app, url = server
    code, h, body = _get(url)
    assert code == 200 and b"<html" in body.lower()
    assert h["X-Content-Type-Options"] == "nosniff" and "frame-ancestors 'self'" in h["Content-Security-Policy"]
    assert "default-src 'none'" in h["Content-Security-Policy"] and h["Cache-Control"] == "no-store"
    assert "Python" not in h.get("Server", "")
    code, h, body = _get(url, "api/status")
    assert code == 200 and h["Content-Type"] == "application/json" and "k" not in json.loads(body).get("trips", {})


def test_no_secrets_in_the_status_answer(server):
    app, url = server
    _, _, body = _get(url, "api/status")
    assert app.KEY and app.KEY.encode() not in body


def test_paths_never_reach_the_file_system(server):
    app, url = server
    for path in ("../config.yaml", "..%2f..%2fetc%2fpasswd", "web/../app.py", "options.json"):
        code, _, body = _get(url, path)
        assert code == 200 and b"api_key" not in body and b"root:" not in body and b"<html" in body.lower()


def test_only_the_ingress_gateway_may_connect(make_app):
    app = make_app()
    app.INGRESS = "172.30.32.2"
    for client, code in (("10.0.0.9", 403), ("172.30.33.5", 403), ("172.30.32.2", 200), ("127.0.0.1", 200)):
        h = app.H.__new__(app.H)
        h.client_address = (client, 1)
        h.path = "/"
        sent = {}
        h._send = lambda c, body, ctype, sent=sent: sent.update(code=c)
        h._get = lambda sent=sent: sent.update(code=200)
        h.do_GET()
        assert sent["code"] == code, client


def test_page_request_errors_answer_500_without_details(make_app):
    app = make_app()
    h = app.H.__new__(app.H)
    h.client_address = ("127.0.0.1", 1)
    sent = {}
    h._send = lambda c, body, ctype: sent.update(code=c, body=body)

    def boom():
        raise RuntimeError("secret detail")
    h._get = boom
    h.do_GET()
    assert sent["code"] == 500 and b"secret" not in sent["body"]


def test_usual_departures_are_normalised(make_app):
    app = make_app()
    assert app.usual_list("6:42; 07:12 ,7:42") == ["06:42", "07:12", "07:42"]
    assert app.usual_list("") == []


def test_manifest_rejects_bad_times(make_app):
    import re, yaml, pathlib
    schema = yaml.safe_load((pathlib.Path(__file__).parents[1] / "config.yaml").read_text())["schema"]
    t = re.search(r"match\((.*)\)$", schema["window_start"]).group(1)
    u = re.search(r"match\((.*)\)\?$", schema["usual_departure"]).group(1)
    assert all(re.match(t, v) for v in ("06:30", "6:30", "23:59")) and not any(re.match(t, v) for v in ("24:00", "6:30am", ""))
    assert all(re.match(u, v) for v in ("06:42,07:12", "6:42; 7:12", "")) and not re.match(u, "garbage")


def test_weather_warning_alone_does_not_make_an_event_relevant(make_app, fake):
    """Found end to end: the snow outlook made an unrelated Arlanda event a red disruption."""
    app = make_app()
    _trips(app, 4, 0, [])
    _trips(app, 5, 7, ["snow"], start=10)
    fake.hour(at(D, "07:00"), **SNOWY)
    fake.train(8000, D, SOUTH)
    fake.message("Gävle-Arlanda-Stockholm", ["Sva", "U"], at(D, "04:00"), expected_end=at(D, "23:00"))
    app.refresh(at(D, "06:10"))
    s = app.state["trips"]["morning"]
    assert app.focus(s["trains"], at(D, "06:10"))["likely_late"] is True
    assert s["disruptions"] == [] and [d["header"] for d in s["nearby"]] == ["Gävle-Arlanda-Stockholm"]

"""Tests for 1.8.0: UL buses from Trafiklab when a train is cancelled, and on the weekend tab to Uppsala."""
import json
from datetime import date, timedelta

from conftest import SOUTH, at
from test_app import D, server, browser  # noqa: F401  (shared fixtures)
from test_disruptions_and_mqtt import page_with, _status  # noqa: F401

SAT = date(2026, 11, 28)
KEY = "tl-secret-key-123"


def morning_buses(tl, day=D):
    tl.trip("A110", 110, day, [("Uppsala Centralstation", "06:30"), ("Storvreta", "06:55")])            # ends here...
    tl.trip("B115", 115, day, [("Storvreta", "07:00"), ("Uppsala Centralstation", "07:25")])            # ...back as 115
    tl.trip("C115", 115, day, [("Uppsala Centralstation", "06:40"), ("Storvreta", "07:05"), ("Vattholma", "07:15")])
    tl.trip("D110", 110, day, [("Storvreta", "07:30"), ("Uppsala Centralstation", "07:55")], delay=3)
    tl.trip("E115", 115, day, [("Uppsala Centralstation", "07:10"), ("Storvreta", "07:35"), ("Uppsala Centralstation", "08:00")])
    tl.trip("F110", 110, day, [("Storvreta", "07:45"), ("Uppsala Centralstation", "08:10")], canceled=True)
    tl.trip("G110", 110, day, [("Storvreta", "08:10"), ("Uppsala Centralstation", "08:35")])            # outside ±30


def test_cancelled_morning_train_shows_buses_to_uppsala_before_and_after(make_app, fake):
    app = make_app(trafiklab_key=KEY, usual_departure="07:20")
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)
    app.refresh(at(D, "06:45"))
    b = app.state["trips"]["morning"]["bus"]
    assert b["reason"] == "cancelled" and b["around"] == "07:20" and b["to_city"] is True
    assert b["from"] == "Storvreta" and b["to"] == "Uppsala Centralstation" and b["error"] is None
    got = [(x["planned"], x["line"], x["expected"], x["arrives"], x["cancelled"]) for x in b["list"]]
    assert got == [("07:00", "115", "07:00", "07:25", False),          # the 110 that turned around
                   ("07:30", "110", "07:33", "07:58", False),
                   ("07:35", "115", "07:35", "08:00", False),          # loop trip that ends in Uppsala
                   ("07:45", "110", "07:45", "08:10", True)]
    assert b["list"][1]["delay"] == 3 and b["list"][0]["platform"] == "B"


def test_bus_going_away_from_uppsala_is_left_out_whatever_its_number(make_app, fake):
    app = make_app(trafiklab_key=KEY)
    morning_buses(fake.tl)
    lines = [(x["planned"], x["line"]) for x in app.buses(True, at(D, "07:05"), 10, 10)]
    assert ("07:05", "115") not in lines and lines == [("07:00", "115")]


def test_bus_lines_option_limits_the_lines(make_app, fake):
    app = make_app(trafiklab_key=KEY, bus_lines="115")
    morning_buses(fake.tl)
    assert {x["line"] for x in app.buses(True, at(D, "07:20"), 30, 30)} == {"115"}


def test_cancelled_evening_train_shows_buses_from_uppsala_home(make_app, fake):
    app = make_app(trafiklab_key=KEY)
    fake.tl.trip("H110", 110, D, [("Uppsala Centralstation", "16:30"), ("Storvreta", "16:55")])
    fake.tl.trip("I115", 115, D, [("Uppsala Centralstation", "16:50"), ("Storvreta", "17:15"), ("Vattholma", "17:25")])
    fake.tl.trip("J115", 115, D, [("Storvreta", "16:45"), ("Uppsala Centralstation", "17:10")])     # wrong way
    fake.tl.trip("K900", 900, D, [("Uppsala Centralstation", "16:40"), ("Vattholma", "17:20")])     # doesn't stop here
    ev = app.WORK_TRIPS[1]
    b = app.bus_card(ev, {"status": "cancelled", "planned": "17:00"}, at(D, "16:20"))
    assert b["to_city"] is False and b["from"] == "Uppsala Centralstation" and b["to"] == "Storvreta"
    assert [(x["planned"], x["line"], x["arrives"]) for x in b["list"]] == [("16:30", "110", "16:55"), ("16:50", "115", "17:15")]


def test_no_bus_calls_while_the_train_runs(make_app, fake):
    app = make_app(trafiklab_key=KEY)
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH)
    app.refresh(at(D, "06:45"))
    assert app.state["trips"]["morning"]["bus"] is None and fake.tl.urls == []


def test_no_key_no_buses(make_app, fake):
    app = make_app()
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)
    app.refresh(at(D, "06:45"))
    assert app.BUS_ON is False and app.state["trips"]["morning"]["bus"] is None and fake.tl.urls == []


def test_bus_card_ends_after_the_window(make_app, fake):
    app = make_app(trafiklab_key=KEY)
    assert app.bus_card(app.WORK_TRIPS[0], {"status": "cancelled", "planned": "07:20"}, at(D, "07:51")) is None


def test_weekend_tab_to_uppsala_shows_the_next_buses(make_app, fake):
    app = make_app(trafiklab_key=KEY)
    morning_buses(fake.tl, SAT)
    app.refresh(at(SAT, "06:50"))                                    # no trains at all in the fake
    b = app.state["trips"]["to_uppsala"]["bus"]
    assert b["reason"] == "next" and [x["planned"] for x in b["list"]] == ["07:00", "07:30", "07:35"]   # one hour from 06:45
    assert app.state["trips"]["to_gavle"]["bus"] is None


def test_stop_lookup_is_done_once_and_remembered(make_app, fake, tmp_path, capsys):
    app = make_app(trafiklab_key=KEY)
    morning_buses(fake.tl)
    app.buses(True, at(D, "07:20"), 30, 30)
    app.buses(True, at(D, "07:20"), 30, 30)
    assert sum("/stops/name/" in u for u in fake.tl.urls) == 2              # Storvreta and Uppsala, once each
    saved = json.loads((tmp_path / "trafiklab.json").read_text())["areas"]
    assert saved["Storvreta"] == {"id": "740000751", "name": "Storvreta"}
    assert "bus stop 'Uppsala Centralstation' is Uppsala Centralstation (740000005)" in capsys.readouterr().out
    app2 = make_app(trafiklab_key=KEY)
    fake.tl.urls.clear()
    app2.bus_area("Storvreta")
    assert fake.tl.urls == []                                                # remembered across restarts


def test_departures_and_trips_are_cached(make_app, fake):
    app = make_app(trafiklab_key=KEY)
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)
    app.refresh(at(D, "06:45"))
    n = len(fake.tl.urls)
    app.refresh(at(D, "06:46"))
    assert len(fake.tl.urls) == n                                            # nothing new within 5 minutes
    assert sum("/departures/" in u for u in fake.tl.urls) == 2 and sum("/trips/" in u for u in fake.tl.urls) == 5   # 06:45 and 07:45 hours    # one per bus in the window


def test_30_day_budget_stops_calls(make_app, fake, tmp_path, capsys):
    app = make_app(trafiklab_key=KEY, trafiklab_calls_per_30_days=500)
    morning_buses(fake.tl)
    today = app.datetime.now(app.TZ).date()
    old = (today - timedelta(days=30)).isoformat()
    (tmp_path / "trafiklab.json").write_text(json.dumps({"days": {today.isoformat(): 300, (today - timedelta(days=29)).isoformat(): 200,
                                                                  old: 99999},
                                                         "areas": {"Storvreta": {"id": "740000751", "name": "Storvreta"}}}))
    b = app.bus_card(app.WORK_TRIPS[0], {"status": "cancelled", "planned": "07:20"}, at(D, "06:45"))
    assert fake.tl.urls == [] and "last 30 days used up" in b["error"]
    assert capsys.readouterr().out.count("calls in the last 30 days") == 1
    (tmp_path / "trafiklab.json").write_text(json.dumps({"days": {old: 99999}, "calls": {"2026-11": 5}}))
    app.bus_area("Storvreta")
    saved = json.loads((tmp_path / "trafiklab.json").read_text())
    assert saved["days"] == {today.isoformat(): 1} and "calls" not in saved             # days older than 30 dropped


def test_default_budget_and_slowdown(make_app, tmp_path):
    app = make_app(trafiklab_key=KEY)
    assert app.TL_LIMIT == 80000 and app.tl_slowdown() == 1
    today = app.datetime.now(app.TZ).date().isoformat()
    for used, factor in ((39999, 1), (40000, 2), (64000, 4)):
        (tmp_path / "trafiklab.json").write_text(json.dumps({"days": {today: used}}))
        assert app.tl_slowdown() == factor


def test_live_refresh_rates(make_app, fake, monkeypatch):
    app = make_app(trafiklab_key=KEY)
    morning_buses(fake.tl)
    clock = [1000.0]
    monkeypatch.setattr(app.time, "time", lambda: clock[0])
    card = lambda: app.bus_card(app.WORK_TRIPS[0], {"status": "cancelled", "planned": "07:20"}, at(D, "06:45"))
    card()
    count = lambda kind: sum(f"/{kind}/" in u for u in fake.tl.urls)
    assert (count("departures"), count("trips")) == (2, 5)     # two Trafiklab hours cover 06:50-07:50
    clock[0] += 59; card()
    assert (count("departures"), count("trips")) == (2, 5)
    clock[0] += 2; card()                                  # departures every minute
    assert (count("departures"), count("trips")) == (4, 5)
    clock[0] += 60; card()                                 # each bus's stops and arrival every two minutes
    assert (count("departures"), count("trips")) == (6, 10)


def test_weekend_nights_are_slow(make_app, fake, monkeypatch):
    app = make_app(trafiklab_key=KEY)
    clock = [1000.0]
    monkeypatch.setattr(app.time, "time", lambda: clock[0])
    wk = app.OFF_TRIPS[0]
    app.bus_card(wk, None, at(SAT, "02:00"))
    clock[0] += 600
    app.bus_card(wk, None, at(SAT, "02:10"))
    assert sum("/departures/" in u for u in fake.tl.urls) == 1               # 15 minutes at night


def test_rejected_key_gives_a_clear_error_and_is_never_shown(make_app, fake, capsys):
    app = make_app(trafiklab_key=KEY)
    fake.tl.fail = 401
    fake.train(8000, D, SOUTH, canceled=True)
    app.refresh(at(D, "06:45"))
    b = app.state["trips"]["morning"]["bus"]
    assert b["error"] == "Trafiklab didn't accept the key, check trafiklab_key"
    out = capsys.readouterr().out
    assert "check trafiklab_key" in out and KEY not in out
    assert KEY not in json.dumps(app.state, default=str)
    assert all(f"key={KEY}" in u for u in fake.tl.urls)                       # ...but it is sent to Trafiklab


def test_trip_details_missing_falls_back_to_the_sign(make_app, fake):
    app = make_app(trafiklab_key=KEY)
    morning_buses(fake.tl)
    get = fake.tl.get

    def no_trips(url):
        if "/trips/" in url:
            import urllib.error
            raise urllib.error.HTTPError(url, 404, "Not found", {}, None)
        return get(url)
    app.get_json = lambda url: no_trips(url)
    got = [(x["planned"], x["arrives"]) for x in app.buses(True, at(D, "07:05"), 10, 10)]
    assert got == [("07:00", None)]                     # sign says Uppsala; 07:05 says Vattholma and is left out


def test_odd_departures_are_skipped(make_app, fake):
    app = make_app(trafiklab_key=KEY)
    morning_buses(fake.tl)
    get = fake.tl.get

    def odd(url):
        res = get(url)
        if "/departures/" in url:
            res["departures"] = [None, 5, {"route": "x"}, {"route": {"transport_mode": "BUS"}, "scheduled": "nonsense"}] + res["departures"]
        return res
    app.get_json = odd
    assert [x["planned"] for x in app.buses(True, at(D, "07:20"), 30, 30)] == ["07:00", "07:30", "07:35", "07:45"]


def test_sensor_has_the_buses(make_app, fake, monkeypatch):
    app = make_app(trafiklab_key=KEY, usual_departure="07:20")
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(at(D, "06:45"))
    m = sent["morning"]
    assert m["next_bus"] == "07:00 (115)" and m["next_bus_arrives"] == "07:25"
    assert m["buses"][3] == {"line": "110", "planned": "07:45", "expected": "07:45", "arrives": "08:10", "cancelled": True}


def test_manifest_bus_options(make_app):
    import pathlib, re, yaml
    cfg = yaml.safe_load((pathlib.Path(__file__).parents[1] / "config.yaml").read_text())
    assert cfg["schema"]["trafiklab_key"] == "password?" and cfg["options"]["trafiklab_key"] == ""
    pat = re.search(r"match\((.*)\)\?$", cfg["schema"]["bus_lines"]).group(1)
    assert re.match(pat, "110, 115") and re.match(pat, "") and not re.match(pat, "110<script>")


# ---------------------------------------------------------------- the page

BUS = {"reason": "cancelled", "around": "07:20", "to_city": True, "from": "Storvreta", "to": "Uppsala Centralstation",
       "lines": [], "error": None, "list": [
           {"line": "115", "planned": "07:00", "expected": "07:00", "delay": 0, "cancelled": False, "arrives": "07:25",
            "platform": "B", "direction": "Uppsala"},
           {"line": "110", "planned": "07:30", "expected": "07:33", "delay": 3, "cancelled": False, "arrives": "07:58",
            "platform": None, "direction": "Uppsala"},
           {"line": "110", "planned": "07:45", "expected": "07:45", "delay": 0, "cancelled": True, "arrives": "08:10",
            "platform": "B", "direction": "Uppsala"}]}


def test_page_shows_buses_under_a_cancelled_train(server, page_with):
    app, url = server
    d = _status(url)
    d["trips"]["morning"]["focus"].update(status="cancelled")
    d["trips"]["morning"]["bus"] = BUS
    text, errors = page_with(d)
    assert errors == []
    assert "🚌 Bus instead, around 07:20" in text and "Storvreta → Uppsala C" in text
    assert "arr. Uppsala C 07:25 · stop B" in text and "+3" in text and "Cancelled" in text


def test_page_weekend_buses_in_swedish_and_errors(server, page_with):
    app, url = server
    d = _status(url)
    d["lang"] = "sv"
    d["trips"]["morning"]["bus"] = {**BUS, "reason": "next"}
    text, errors = page_with(d)
    assert errors == [] and "Bussar till Uppsala C" in text and "framme Uppsala C 07:25 · läge B" in text
    d["trips"]["morning"]["bus"] = {**BUS, "list": [], "error": "<b>bad</b>"}
    text, errors = page_with(d)
    assert errors == [] and "Busstider saknas: <b>bad</b>" in text      # shown as text, not HTML


def test_buses_that_have_left_are_marked_and_not_the_next_bus(make_app, fake, monkeypatch):
    app = make_app(trafiklab_key=KEY, usual_departure="07:20")
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(at(D, "07:10"))
    b = app.state["trips"]["morning"]["bus"]
    assert [x["gone"] for x in b["list"]] == [True, False, False, False]
    assert sent["morning"]["next_bus"] == "07:33 (110)" and sent["morning"]["next_bus_arrives"] == "07:58"


def test_buses_stay_after_the_card_moves_on_from_a_cancelled_usual_train(make_app, fake):
    app = make_app(trafiklab_key=KEY, usual_departure="07:20, 07:50")
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)
    fake.train(8002, D, [(l, h) for l, h in __import__("conftest").shift(SOUTH, 30)])
    app.refresh(at(D, "07:25"))
    s = app.state["trips"]["morning"]
    assert app.focus(s["trains"], at(D, "07:25"), "07:20, 07:50")["planned"] == "07:50"
    assert s["bus"]["around"] == "07:20" and [x["planned"] for x in s["bus"]["list"]][:2] == ["07:00", "07:30"]
    app.refresh(at(D, "07:51"))
    assert app.state["trips"]["morning"]["bus"] is None                        # 30 minutes after: gone


def test_a_cancelled_train_you_dont_take_shows_no_buses(make_app, fake):
    app = make_app(trafiklab_key=KEY, usual_departure="07:50")
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)
    fake.train(8002, D, __import__("conftest").shift(SOUTH, 30))
    app.refresh(at(D, "07:25"))
    assert app.state["trips"]["morning"]["bus"] is None and fake.tl.urls == []


def test_weekend_tab_reuses_the_same_question_every_minute(make_app, fake, monkeypatch):
    app = make_app(trafiklab_key=KEY)
    morning_buses(fake.tl, SAT)
    clock = [1000.0]
    monkeypatch.setattr(app.time, "time", lambda: clock[0])
    for minute in ("06:45", "06:46", "06:47"):
        clock[0] += 20
        app.bus_card(app.OFF_TRIPS[0], None, at(SAT, minute))
    deps = [u for u in fake.tl.urls if "/departures/" in u]
    assert len(deps) == 1 and "/2026-11-28T06:45" in deps[0]

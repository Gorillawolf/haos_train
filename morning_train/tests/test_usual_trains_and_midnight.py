"""Tests for 1.10.1: usual departures near the timetable, evening buses, midnight, and fewer history writes."""
from datetime import timedelta

import yaml

from conftest import ADDON, SOUTH, at, shift
from test_app import D, browser, server  # noqa: F401  (shared fixtures)
from test_disruptions_and_mqtt import page_with, _status  # noqa: F401
from test_buses import KEY


def test_usual_match(make_app):
    app = make_app()
    planned = ["06:38", "07:09", "07:38", "07:41"]
    assert app.usual_match("06:38,07:39", planned) == {"06:38", "07:38"}      # exact, and the nearest
    assert app.usual_match("07:41", planned) == {"07:41"}                       # exact wins over near
    assert app.usual_match("07:13", planned) == {"07:09"}                       # 4 minutes later or earlier still counts
    assert app.usual_match("07:05", planned) == {"07:09"}
    assert app.usual_match("07:14", planned) == app.usual_match("07:04", planned) == set()      # 5 is another train
    assert app.usual_match("07:39", ["07:38", "07:39"], exact_first=False) == {"07:38", "07:39"}
    assert app.usual_match("nonsense", planned) == set()


def test_usual_train_moved_a_minute_still_gets_alerts(make_app, fake):
    app = make_app(usual_departure="07:21")
    fake.train(8000, D, SOUTH, canceled=True)                                   # 07:20
    fake.train(8002, D, shift(SOUTH, 30))
    app.refresh(at(D, "06:45"))
    st = app.state["trips"]["morning"]
    assert st["alert"]["kind"] == "cancelled" and st["alert"]["train"] == "07:20"
    assert st["usual_missing"] == []


def test_missing_usual_train_is_reported_once_and_never_alerts_for_others(make_app, fake, capsys):
    app = make_app(usual_departure="07:05")
    fake.train(8000, D, SOUTH, canceled=True)
    app.refresh(at(D, "06:45"))
    app.refresh(at(D, "06:46"))
    st = app.state["trips"]["morning"]
    assert st["usual_missing"] == ["07:05"] and st["alert"] is None
    assert capsys.readouterr().out.count("no train at 07:05 today") == 1


def test_page_shows_missing_usual_train(server, page_with):  # noqa: F811
    st = _status(server[1])
    st["trips"][st["default"]]["usual_missing"] = ["07:05"]
    text, errors = page_with(st)
    assert "No train at 07:05 today" in text and errors == []


def _train(i, hm, status="on_time"):
    h, m = map(int, hm.split(":"))
    return {"id": i, "planned": hm, "expected": hm, "minutes": h * 60 + m, "delay": 0, "status": status,
            "departed": False, "track": "1", "to": "x"}


def test_midnight_arrivals_sort_after_the_evening(make_app, monkeypatch):
    app = make_app()
    trains = [_train("1", "23:30"), _train("2", "23:55")]
    monkeypatch.setattr(app, "train_arrivals", lambda *a: {"1": ("23:50", "23:50", False), "2": ("00:15", "00:15", False)})
    now = at(D, "23:20")
    o = app.travel_options(app.OFF_TRIPS[1], trains[0], trains, now)
    assert [x["id"] for x in o["list"]] == ["1", "2"] and o["best"]["id"] == "1"
    assert not any(k.startswith("_") for x in o["list"] for k in x)
    trains[1].update(expected="00:10", delay=15)                                # leaves after midnight: still an option
    o = app.travel_options(app.OFF_TRIPS[1], trains[0], trains, now)
    late = next(x for x in o["list"] if x["id"] == "2")
    assert late["reachable"] and late["depart"] == "00:10"


def test_evening_cancellation_offers_buses_home_and_no_key_hint(make_app, monkeypatch):
    app = make_app(trafiklab_key=KEY)
    ev, trains = app.WORK_TRIPS[1], [_train("1", "17:10", "cancelled"), _train("2", "18:10")]
    monkeypatch.setattr(app, "train_arrivals", lambda *a: {})
    o = app.travel_options(ev, trains[0], trains, at(D, "17:00"))
    assert o["buses"] is False and o["need_key"] is False                       # the page then shows the bus card too


def test_key_hint_only_where_buses_could_show(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(app, "train_arrivals", lambda *a: {})
    trains = [_train("1", "07:20")]
    assert app.travel_options(app.WORK_TRIPS[0], trains[0], trains, at(D, "07:00"))["need_key"] is True
    assert app.travel_options(app.WORK_TRIPS[1], trains[0], trains, at(D, "07:00"))["need_key"] is False


def test_page_shows_options_and_buses_home_together(server, page_with):  # noqa: F811
    st = _status(server[1])
    T = st["trips"][st["default"]]
    T["options"] = {"reason": "cancelled", "trouble": "17:10", "to": "Gävle C", "list": [], "best": None, "buses": False,
                    "need_key": False, "bus_error": None, "walk_station": 0, "walk_bus": 0, "updated": "17:00"}
    T["bus"] = {"reason": "cancelled", "around": "17:10", "from": "Uppsala Centralstation", "to": "Storvreta",
                "error": None, "list": [{"line": "110", "planned": "17:15", "expected": "17:15", "delay": 0,
                                          "cancelled": False, "arrives": "17:40", "platform": None, "direction": ""}]}
    text, errors = page_with(st)
    assert "Bus instead" in text and "17:15" in text and "Trafiklab key" not in text and errors == []


def test_page_time_axis_across_midnight(server, page_with):  # noqa: F811
    st = _status(server[1])
    T = st["trips"][st["default"]]
    row = {"mode": "train", "line": None, "delay": 0, "cancelled": False, "arrive_planned": None, "where": None, "walk": 0,
           "reachable": True, "no_bike": False, "likely": None, "mine": False, "best": False}
    T["options"] = {"reason": "late", "trouble": "23:30", "to": "Gävle C", "best": None, "buses": False, "need_key": False,
                    "bus_error": None, "walk_station": 0, "walk_bus": 0, "updated": "23:20",
                    "list": [{**row, "id": "1", "planned": "23:30", "depart": "23:30", "arrive": "23:50", "leave": "23:30"},
                             {**row, "id": "2", "planned": "23:55", "depart": "23:55", "arrive": "00:15", "leave": "23:55"}]}
    text, errors = page_with(st)
    assert "23:30" in text and "00:00" in text and "12:00" not in text and errors == []


def test_unchanged_day_is_not_written_again(make_app, monkeypatch):
    app = make_app()
    rows = [{**_train("1", "07:20"), "ahead": {"delay": 2, "gap": 30}}]
    writes, real = [], app.save_hist
    monkeypatch.setattr(app, "save_hist", lambda h: (writes.append(1), real(h)))
    app.record(D, "morning", rows)
    app.record(D, "morning", rows)
    assert len(writes) == 1
    rows[0]["delay"] = 5
    app.record(D, "morning", rows)
    app.record(D + timedelta(days=1), "morning", rows)
    assert len(writes) == 3 and app.read_hist()["morning"][D.isoformat()]["1"]["delay"] == 5


def test_examples_use_sensors_that_run_on_the_right_days():
    root = ADDON + "/../examples/"
    a = yaml.safe_load(open(root + "train_delay_notification.yaml"))
    assert a["triggers"][0]["entity_id"] == ["sensor.morning_train", "sensor.evening_train"]
    assert "!= 'unavailable'" in yaml.safe_load(open(root + "dashboard_card.yaml"))["content"]

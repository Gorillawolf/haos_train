"""Tests for 1.10.0: other ways to get there — trains and buses on one list, sorted by arrival."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from conftest import SOUTH, at, shift
from test_app import D, browser  # noqa: F401
from test_buses import KEY, morning_buses


def opts(app, now, **kw):
    tr = app.WORK_TRIPS[0]
    s = app.state["trips"]["morning"]
    f = app.focus(s["trains"], now, tr["usual"])
    return app.travel_options(tr, f, s["trains"], now, **kw)


def test_cancelled_train_gets_trains_and_buses_sorted_by_arrival(make_app, fake):
    app = make_app(trafiklab_key=KEY, usual_departure="07:20", walk_to_station_minutes=8, walk_to_bus_minutes=4)
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)                       # 07:20, would arrive 07:30
    fake.train(8002, D, shift(SOUTH, 30))                           # 07:50 -> 08:00
    app.refresh(at(D, "06:45"))
    o = app.state["trips"]["morning"]["options"]
    assert o["reason"] == "cancelled" and o["trouble"] == "07:20" and o["open"] is True
    got = [(x["mode"], x["depart"], x["arrive"], x["cancelled"]) for x in o["list"]]
    assert got[0] == ("bus", "07:00", "07:25", False)               # arrives first
    assert ("train", "07:50", "08:00", False) in got
    assert got[-2:] == [("train", "07:20", "07:30", True), ("bus", "07:45", "08:10", True)] or \
        all(c for *_, c in got[-2:])                                 # cancelled ones last
    best = [x for x in o["list"] if x["best"]]
    assert len(best) == 1 and best[0]["depart"] == "07:00" and best[0]["leave"] == "06:56"   # 4 min walk
    tr_ = next(x for x in o["list"] if x["mode"] == "train" and x["depart"] == "07:50")
    assert tr_["leave"] == "07:42" and tr_["walk"] == 8


def test_cancellation_push_names_the_fastest_way(make_app, fake):
    app = make_app(trafiklab_key=KEY, usual_departure="07:20", language="sv")
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)
    fake.train(8002, D, shift(SOUTH, 30))
    app.refresh(at(D, "06:45"))
    a = app.state["trips"]["morning"]["alert"]
    assert a["kind"] == "cancelled" and "Snabbast: buss 115 07:00, framme 07:25." in a["message"]


def test_no_trouble_no_options_in_status_but_page_can_ask(make_app, fake):
    app = make_app(usual_departure="07:20")                         # no Trafiklab key: trains only
    fake.train(8000, D, SOUTH)
    fake.train(8002, D, shift(SOUTH, 30))
    app.refresh(at(D, "06:45"))
    assert app.state["trips"]["morning"]["options"] is None
    o = app.options_for_page("morning", at(D, "06:45"))
    assert o["buses"] is False and [x["depart"] for x in o["list"]] == ["07:20", "07:50"]
    assert o["list"][0]["best"] and o["list"][0]["arrive"] == "07:30"
    calls = fake.calls
    app.options_for_page("morning", at(D, "06:46"))
    assert fake.calls == calls                                       # cached


def test_missed_options_are_marked(make_app, fake):
    app = make_app(usual_departure="07:20", walk_to_station_minutes=15)
    fake.train(8000, D, SOUTH)
    fake.train(8002, D, shift(SOUTH, 30))
    app.refresh(at(D, "07:10"))
    o = opts(app, at(D, "07:10"))
    first = next(x for x in o["list"] if x["depart"] == "07:20")
    assert first["reachable"] is False and not first["best"]        # 15 min walk: can't make it
    assert next(x for x in o["list"] if x["best"])["depart"] == "07:50"


@pytest.fixture
def live(make_app, fake):
    app = make_app(trafiklab_key=KEY, usual_departure="07:20", walk_to_bus_minutes=4)
    morning_buses(fake.tl)
    fake.train(8000, D, SOUTH, canceled=True)
    fake.train(8002, D, shift(SOUTH, 30))
    now = at(D, "06:45")
    app.refresh(now)

    class Frozen(app.datetime):
        @classmethod
        def now(cls, tz=None):
            return now
    app.datetime = Frozen
    srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield app, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None


def test_endpoints(live):
    app, url = live
    st, o = get(url + "/api/options?trip=morning")
    assert st == 200 and o["list"]
    bus = next(x for x in o["list"] if x["mode"] == "bus" and not x["cancelled"])
    st, b = get(url + "/api/bustrip?trip=morning&id=" + bus["id"])
    assert st == 200 and [s["name"] for s in b["stops"]][-1] == "Uppsala Centralstation"
    for q, code in (("trip=morning&id=ZZZ:2026-11-27", 404), ("trip=morning&id=../x", 400),
                    ("trip=nowhere", 404), ("trip=MORNING'", 400)):
        path = "/api/bustrip?" if "id=" in q else "/api/options?"
        assert get(url + path + q)[0] == code


def test_page_shows_combined_options_and_bus_stops(live, browser):  # noqa: F811
    app, url = live
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url + "/")
    page.wait_for_selector(".opts .orow")
    card = page.inner_text(".opts")
    assert "Other ways to Uppsala" in card and "fastest" in card and "Bus 115" in card and "Train 8002" in card
    assert "Leave" in card and "06:56" in card
    page.click(".opts .orow:has-text('Bus 115')")
    page.wait_for_selector(".bstops div")
    assert "Uppsala Centralstation" in page.inner_text(".bstops")
    page.set_viewport_size({"width": 360, "height": 900})
    assert page.evaluate("document.documentElement.scrollWidth") <= 360
    page.close()
    assert errors == []


def test_closed_card_opens_on_tap(make_app, fake, browser):  # noqa: F811
    app = make_app(usual_departure="07:20")
    fake.train(8000, D, SOUTH)
    fake.train(8002, D, shift(SOUTH, 30))
    now = at(D, "06:45")
    app.refresh(now)

    class Frozen(app.datetime):
        @classmethod
        def now(cls, tz=None):
            return now
    app.datetime = Frozen
    srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    page = browser.new_page()
    page.goto(f"http://127.0.0.1:{srv.server_port}/")
    page.wait_for_selector(".opts .optbtn")
    assert page.locator(".opts .orow").count() == 0
    page.click(".opts .optbtn")
    page.wait_for_selector(".opts .orow")
    assert page.locator(".opts .orow").count() == 2 and "Trafiklab" in page.inner_text(".opts")
    page.close()
    srv.shutdown()

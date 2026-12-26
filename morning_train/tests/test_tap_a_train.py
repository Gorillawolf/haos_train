"""Tests for 1.9.2: after your usual train has left, the next one is shown; any listed train can be tapped to see
its stops and arrival times."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from conftest import SOUTH, at, shift
from test_app import D, browser  # noqa: F401  (shared fixture)

EARLY = shift(SOUTH, -30)            # 06:50 at Storvreta, arrives Uppsala 07:00
NOW = at(D, "07:30")


@pytest.fixture
def live(make_app, fake):
    """07:30: the 06:50 and the usual 07:20 have both left, the 07:50 is next."""
    app = make_app(usual_departure="07:20")
    fake.train(7990, D, EARLY, actual={s: 1 for s, _ in EARLY})
    fake.train(8000, D, SOUTH, actual={s: 2 for s, _ in SOUTH})
    fake.train(8002, D, shift(SOUTH, 30))
    app.refresh(NOW)

    class Frozen(app.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW
    app.datetime = Frozen
    srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield app, f"http://127.0.0.1:{srv.server_port}", fake
    srv.shutdown()


def get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None


def test_next_train_shown_after_usual_has_left(live):
    app, url, _ = live
    st, d = get(url + "/api/status")
    assert d["trips"]["morning"]["focus"]["id"] == "8002"


def test_route_for_a_tapped_train(live):
    app, url, fake = live
    calls = fake.calls
    st, r = get(url + "/api/route?trip=morning&train=7990")
    assert st == 200 and r["id"] == "7990"
    names = [s["name"] for s in r["stops"]]
    assert names[-1].startswith("Uppsala") and r["stops"][-1]["dest"] is True
    assert r["stops"][-1]["time"] == "07:01" and r["stops"][-1]["late"] == 1      # arrival time, 1 min late
    assert r["position"]["kind"] == "arrived"
    assert fake.calls == calls + 1
    get(url + "/api/route?trip=morning&train=7990")
    assert fake.calls == calls + 1                                                  # cached


def test_route_for_the_shown_train_needs_no_call(live):
    app, url, fake = live
    calls = fake.calls
    st, r = get(url + "/api/route?trip=morning&train=8002")
    assert st == 200 and r["id"] == "8002" and fake.calls == calls


@pytest.mark.parametrize("q,code", [("trip=morning&train=1234", 404),     # not one of today's listed trains
                                    ("trip=nowhere&train=7990", 404),
                                    ("trip=morning&train=79x0", 400),
                                    ("trip=MORNING%27&train=7990", 400),
                                    ("trip=morning", 400), ("", 400)])
def test_route_refuses_other_requests(live, q, code):
    app, url, fake = live
    calls = fake.calls
    assert get(url + "/api/route?" + q)[0] == code and fake.calls == calls


def test_page_tap_an_earlier_train(live, browser):  # noqa: F811
    app, url, _ = live
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url + "/")
    page.wait_for_selector(".hero")
    assert "07:50" in page.inner_text(".hero .big")
    page.click(".row.pk:has-text('06:50')")
    page.wait_for_selector(".stop.mine")
    assert "06:50" in page.inner_text(".hero .big")
    route = page.inner_text(".card:has(.stop)")
    assert "Uppsala" in route and "07:01" in route                              # its arrival time
    assert page.locator(".row.pk.sel").inner_text().startswith("06:50")
    page.click("button.back")
    assert "07:50" in page.inner_text(".hero .big")
    page.locator(".row.pk").first.focus()
    page.keyboard.press("Enter")                                                # keyboard works too
    page.wait_for_selector(".stop.mine")
    assert "06:50" in page.inner_text(".hero .big")
    page.close()
    assert errors == []

"""Tests for the Morning Train add-on. Run with:  python -m pytest -q tests/"""
import json
import threading
import urllib.request
from datetime import date, datetime, timedelta

import pytest

from conftest import SOUTH, TZ, at, shift

D = date(2026, 11, 27)            # a Friday
NOW = at(D, "07:05")
NORTH = [(loc, hm) for loc, hm in reversed(shift(SOUTH, 600))]  # a northbound train, for direction filtering


# ---------------------------------------------------------------- calendar

def test_easter_known_years(make_app):
    app = make_app()
    assert app.easter(2024) == date(2024, 3, 31)
    assert app.easter(2025) == date(2025, 4, 20)
    assert app.easter(2026) == date(2026, 4, 5)


def test_swedish_holidays_2026(make_app):
    h = make_app().holidays(2026)
    assert h[date(2026, 4, 3)] == "Good Friday"
    assert h[date(2026, 5, 14)] == "Ascension Day"
    assert h[date(2026, 6, 19)] == "Midsummer Eve"
    assert h[date(2026, 10, 31)] == "All Saints’ Day"
    assert date(2026, 12, 24) in h and date(2026, 12, 31) in h


def test_day_off_and_trip_selection(make_app):
    app = make_app()
    assert app.day_off(D) == (False, None)
    assert app.day_off(date(2026, 11, 28)) == (True, "Saturday")
    assert app.day_off(date(2026, 12, 24)) == (True, "Christmas Eve")
    assert [t["key"] for t in app.trips_for(D)] == ["morning", "evening"]
    assert [t["key"] for t in app.trips_for(date(2026, 11, 29))] == ["to_uppsala", "to_gavle"]


# ---------------------------------------------------------------- departures

def test_fetch_statuses_threshold_and_filtering(make_app, fake):
    app = make_app()
    fake.train(8001, D, shift(SOUTH, -40), est={"Sva": 1})          # 06:40, +1: below the 2-min threshold
    fake.train(8002, D, SOUTH, actual={"Sva": 5})                   # 07:20, left 5 min late
    fake.train(8003, D, shift(SOUTH, 30), canceled=True)            # 07:50, cancelled
    fake.train(8004, D, shift(SOUTH, -60), actual={"Sva": -2})      # 06:20 (outside the window)
    fake.train(9001, D, shift(NORTH, -620), dest="Gä")              # northbound: wrong direction
    trains = app.fetch(D, app.WORK_TRIPS[0])
    by = {x["id"]: x for x in trains}
    assert set(by) == {"8001", "8002", "8003"}
    assert by["8001"]["status"] == "on_time" and by["8001"]["delay"] == 1 and by["8001"]["expected"] == "06:41"
    assert by["8002"]["status"] == "delayed" and by["8002"]["delay"] == 5 and by["8002"]["departed"]
    assert by["8003"]["status"] == "cancelled"
    assert by["8001"]["to"] == "Uppsala C"


def test_fetch_delay_exactly_at_threshold_is_delayed(make_app, fake):
    app = make_app()                                                  # threshold defaults to 2 min
    fake.train(8002, D, SOUTH, est={"Sva": 2})
    x = app.fetch(D, app.WORK_TRIPS[0])[0]
    assert x["delay"] == 2 and x["status"] == "delayed"
    app2 = make_app(delay_threshold_minutes=3)
    assert app2.fetch(D, app2.WORK_TRIPS[0])[0]["status"] == "on_time"


def test_fetch_early_train_counts_as_zero_delay(make_app, fake):
    app = make_app(window_start="06:00")
    fake.train(8004, D, shift(SOUTH, -60), actual={"Sva": -2})
    x = app.fetch(D, app.WORK_TRIPS[0])[0]
    assert x["delay"] == 0 and x["status"] == "on_time"


def test_fetch_deduplicates_same_train(make_app, fake):
    app = make_app()
    fake.train(8002, D)
    fake.train(8002, D)
    assert len(app.fetch(D, app.WORK_TRIPS[0])) == 1


def test_focus_follows_usual_departures(make_app):
    app = make_app()
    mk = lambda i, hm, dep=False: {"id": i, "planned": hm, "minutes": int(hm[:2]) * 60 + int(hm[3:]),
                                   "delay": 0, "departed": dep}
    trains = [mk("a", "06:42"), mk("b", "06:57"), mk("c", "07:12")]
    assert app.focus(trains, at(D, "06:00"), "06:42, 07:12")["id"] == "a"
    trains[0]["departed"] = True
    assert app.focus(trains, at(D, "06:45"), "06:42;07:12")["id"] == "c"
    trains[2]["departed"] = True
    assert app.focus(trains, at(D, "08:00"), "06:42,07:12")["id"] == "c"   # all gone: keeps showing the last one
    # Your usual 07:09 has left (and arrived) at 07:30: show the 07:38, not the 07:09
    trains = [mk("a", "06:39", True), mk("b", "07:09", True), mk("c", "07:38")]
    assert app.focus(trains, at(D, "07:30"), "07:09")["id"] == "c"
    assert app.focus(trains, at(D, "07:05"), "07:09")["id"] == "c"          # usual already gone: next one
    trains[1]["departed"] = False
    assert app.focus(trains, at(D, "07:05"), "07:09")["id"] == "b"          # usual still to come: that one
    assert app.focus([], NOW) is None
    assert app.usual_list(" 06:42 ,, 07:12;") == ["06:42", "07:12"]


# ---------------------------------------------------------------- where is the train?

def route(app, fake, actual, tr=None, ident=8000):
    fake.train(ident, D, SOUTH, actual=actual)
    return app.route_for(str(ident), D, tr or app.WORK_TRIPS[0])


def test_position_not_started(make_app, fake):
    r = route(make_app(), fake, {})
    assert r["position"]["kind"] == "not_started"
    assert r["prediction"] is None


def test_position_between_stations_with_observed_delays(make_app, fake):
    r = route(make_app(), fake, {"Gä": 2, "Sk": 2, "Äk": 3, "Tp": 3})
    assert r["position"]["kind"] == "between"
    assert r["position"]["label"] == "Between Tierp and Örbyhus"
    assert r["position"]["sub"] == "4 stops before Storvreta"
    obs = {s["name"]: s["obs"] for s in r["stops"]}
    assert obs["Tierp"] == 3 and obs["Örbyhus"] is None
    done = [s["done_after"] for s in r["stops"]]
    assert done[:3] == [True, True, True] and done[3] is False


def test_position_at_station_when_only_arrived(make_app, fake):
    app = make_app()
    fake.train(8000, D, SOUTH, actual={"Gä": 0, "Tp": 1})
    for x in fake.ann:  # arrived at Örbyhus but not left yet
        if x["LocationSignature"] == "Öb" and x["ActivityType"] == "Ankomst":
            x["TimeAtLocation"] = at(D, "07:08").isoformat()
    r = app.route_for("8000", D, app.WORK_TRIPS[0])
    assert r["position"]["kind"] == "at" and r["position"]["label"] == "At Örbyhus"


def test_position_further_up_the_line(make_app, fake):
    app = make_app()
    tr = {**app.WORK_TRIPS[0], "before": 2}   # only show Vattholma onwards
    r = route(app, fake, {"Gä": 4, "Tp": 4}, tr=tr)
    assert r["position"]["kind"] == "before"
    assert "Tierp" in r["position"]["label"]
    assert r["prediction"]["station"] == "Tierp"   # prediction still uses the far-away report


def test_position_arrived(make_app, fake):
    r = route(make_app(), fake, {loc: 1 for loc, _ in SOUTH})
    assert r["position"]["kind"] == "arrived"


def test_route_for_unknown_station_returns_none(make_app, fake):
    app = make_app()
    fake.train(8000, D, SOUTH[:4])   # never reaches Storvreta
    assert app.route_for("8000", D, app.WORK_TRIPS[0]) is None


# ---------------------------------------------------------------- prediction

def rec(ident, day, final, **up):
    """A learned trip: final delay at Storvreta and {station: (delay, stops_before)}."""
    return {"id": str(ident), "date": day, "final": final, "up": {k: list(v) for k, v in up.items()}}


def test_prediction_default_growth(make_app, fake):
    r = route(make_app(), fake, {"Gä": 2, "Tp": 3})
    p = r["prediction"]
    assert (p["station"], p["observed"], p["stops_left"]) == ("Tierp", 3, 4)
    assert p["method"] == "default" and p["per_stop"] == 0.5
    assert p["delay"] == 5 and p["expected"] == "07:25"
    assert [s["pred"] for s in r["stops"] if s["mine"]] == ["07:25"]


def test_prediction_respects_configured_growth(make_app, fake):
    r = route(make_app(delay_growth_per_stop=1.0), fake, {"Tp": 3})
    assert r["prediction"]["delay"] == 7


def test_prediction_on_time_and_early_upstream(make_app, fake):
    app = make_app()
    assert route(app, fake, {"Tp": 0})["prediction"]["delay"] == 0
    assert app.predict("morning", "x", "Tp", -2, 4, recs=[])["delay"] == 0


def test_prediction_station_history(make_app):
    app = make_app()
    recs = [rec(9000 + i, f"2026-11-{10 + i}", 6, Tp=(2, 4)) for i in range(4)]   # +2 at Tierp -> +6 here
    p = app.predict("morning", "8000", "Tp", 3, 4, recs=recs)
    assert p["method"] == "station" and p["samples"] == 4
    assert p["delay"] == 7          # +3 now, and trains usually lose 4 more minutes from Tierp
    assert p["range"] is None       # fewer than 6 trips: no range yet


def test_prediction_prefers_same_train(make_app):
    app = make_app()
    recs = ([rec(8000, f"2026-11-{10 + i}", 3, Tp=(2, 4)) for i in range(4)] +     # my train: +1 after Tierp
            [rec(9000, f"2026-11-{10 + i}", 9, Tp=(2, 4)) for i in range(4)])      # another train: +7
    p = app.predict("morning", "8000", "Tp", 2, 4, recs=recs)
    assert p["method"] == "same_train" and p["delay"] == 3


def test_prediction_range_with_enough_history(make_app):
    app = make_app()
    finals = [4, 5, 5, 6, 7, 9]
    recs = [rec(9000 + i, f"2026-11-{10 + i}", f, Tp=(2, 4)) for i, f in enumerate(finals)]
    p = app.predict("morning", "8000", "Tp", 2, 4, recs=recs)
    assert p["delay"] == round(app.median(finals))
    lo, hi = p["range"]
    assert lo <= p["delay"] <= hi


def test_prediction_on_time_upstream_but_usually_late_here(make_app):
    app = make_app()
    recs = [rec(9000 + i, f"2026-11-{10 + i}", 3, Tp=(0, 4)) for i in range(4)]
    p = app.predict("morning", "8000", "Tp", 0, 4, recs=recs)
    assert p["method"] == "station" and p["delay"] == 3


def test_prediction_per_stop_fallback_and_cap(make_app):
    app = make_app()
    recs = [rec(9000 + i, f"2026-11-{10 + i}", 5, Öb=(2, 3)) for i in range(4)]   # grows 1 min per stop
    p = app.predict("morning", "8000", "Tp", 3, 4, recs=recs)
    assert p["method"] == "per_stop" and p["per_stop"] == 1.0 and p["delay"] == 7
    wild = [rec(9000 + i, f"2026-11-{10 + i}", 60, Öb=(1, 1)) for i in range(4)]  # absurd growth is capped
    assert app.predict("morning", "8000", "Tp", 1, 2, recs=wild)["per_stop"] == 3.0


def test_median_and_quantile(make_app):
    app = make_app()
    assert app.median([3, 1, 2]) == 2 and app.median([1, 2, 3, 4]) == 2.5
    assert app.quantile([0, 10], .25) == 2.5 and app.quantile([5], .75) == 5


def test_refresh_flags_likely_late_before_trafikverket(make_app, fake):
    app = make_app()
    fake.train(8000, D, SOUTH, actual={"Gä": 2, "Tp": 3})
    app.refresh(NOW)
    f = app.state["trips"]["morning"]["trains"][0]
    assert f["delay"] == 0 and f["status"] == "on_time"      # Trafikverket: nothing yet for Storvreta
    assert f["likely_late"] is True and f["prediction"]["delay"] == 5


def test_refresh_not_likely_late_when_trafikverket_already_agrees(make_app, fake):
    app = make_app()
    fake.train(8000, D, SOUTH, actual={"Tp": 3}, est={"Sva": 6})
    app.refresh(NOW)
    f = app.state["trips"]["morning"]["trains"][0]
    assert f["status"] == "delayed" and f["delay"] == 6 and f["likely_late"] is False


def test_no_prediction_after_leaving_my_station(make_app, fake):
    app = make_app()
    fake.train(8000, D, SOUTH, actual={"Gä": 2, "Tp": 3, "Öb": 3, "Vhm": 4, "Sko": 4, "Sva": 5})
    app.refresh(at(D, "07:26"))
    f = app.state["trips"]["morning"]["trains"][0]
    assert f["prediction"] is None and f["likely_late"] is False and f["departed"]


# ---------------------------------------------------------------- learning

def test_finished_trip_is_learned_once(make_app, fake):
    app = make_app()
    fake.train(8000, D, SOUTH, actual={"Gä": 2, "Tp": 3, "Öb": 3, "Vhm": 4, "Sko": 4, "Sva": 6})
    app.route_for("8000", D, app.WORK_TRIPS[0])
    app.route_for("8000", D, app.WORK_TRIPS[0])
    learned = app.trips_learned("morning")
    assert len(learned) == 1
    r = learned[0]
    assert r["final"] == 6 and r["up"]["Tp"] == [3, 4] and r["up"]["Sko"] == [4, 1]


def test_trip_record_requires_departure_and_upstream_reports(make_app, fake):
    app = make_app()
    fake.train(8000, D, SOUTH, actual={"Tp": 3})
    order, stops = app.route_raw("8000", D)
    assert app.trip_record(order, stops, "Sva", "8000", D) is None          # not left Storvreta yet
    fake.ann.clear()
    fake.train(8000, D, SOUTH, actual={"Sva": 2})
    order, stops = app.route_raw("8000", D)
    assert app.trip_record(order, stops, "Sva", "8000", D) is None          # nothing seen before it


def test_learned_trips_are_capped(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(app, "MAX_TRIPS", 5)
    for i in range(8):
        app.save_trip("morning", rec(8000, f"2026-11-{10 + i:02d}", 3, Tp=(1, 4)))
    dates = sorted(r["date"] for r in app.trips_learned("morning"))
    assert dates == [f"2026-11-{d}" for d in range(13, 18)]


def test_save_trip_reports_duplicates(make_app):
    app = make_app()
    r = rec(8000, "2026-11-20", 3, Tp=(1, 4))
    assert app.save_trip("morning", r) is True
    assert app.save_trip("morning", r) is False


def test_learning_improves_the_next_prediction(make_app, fake):
    app = make_app()
    for back in range(1, 6):          # five days where +2 at Tierp became +5 in Storvreta
        d = D - timedelta(days=back)
        fake.train(8000, d, SOUTH, actual={"Tp": 2, "Öb": 3, "Vhm": 3, "Sko": 4, "Sva": 5})
        app.route_for("8000", d, app.WORK_TRIPS[0])
    p = app.predict("morning", "8000", "Tp", 2, 4)
    assert p["method"] == "same_train" and p["delay"] == 5


# ---------------------------------------------------------------- history backfill from Trafikverket

def workdays_back(n):
    return [D - timedelta(days=b) for b in range(1, n + 1) if (D - timedelta(days=b)).weekday() < 5]


def test_backfill_learns_from_past_days(make_app, fake):
    app = make_app()
    days = workdays_back(10)
    for d in days:
        fake.train(8000, d, SOUTH, actual={"Tp": 2, "Öb": 3, "Sko": 4, "Sva": 5})
        fake.train(8100, d, shift(SOUTH, 30), canceled=True)
    stats = app.backfill(D, days=10, pause=0)
    assert stats["trips"] == len(days) and stats["errors"] == 0
    assert stats["days"] == len(days)
    assert len(app.trips_learned("morning")) == len(days)
    p = app.predict("morning", "8000", "Tp", 2, 4)
    assert p["method"] == "same_train" and p["delay"] == 5 and p["range"] == [5, 5]


def test_backfill_fetches_each_day_only_once(make_app, fake):
    app = make_app()
    for d in workdays_back(5):
        fake.train(8000, d, SOUTH, actual={"Tp": 2, "Sva": 4})
    app.backfill(D, days=5, pause=0)
    calls = fake.calls
    stats = app.backfill(D, days=5, pause=0)
    assert stats["trips"] == 0 and fake.calls == calls


def test_backfill_retries_days_that_failed(make_app, fake):
    app = make_app()
    for d in workdays_back(3):
        fake.train(8000, d, SOUTH, actual={"Tp": 2, "Sva": 4})
    app.sigs.update({"Storvreta": "Sva", "Uppsala C": "U", "Gävle C": "Gä"})   # station lookup cached
    fake.fail = True
    assert app.backfill(D, days=3, pause=0)["errors"] > 0
    fake.fail = False
    assert app.backfill(D, days=3, pause=0)["trips"] == len(workdays_back(3))


def test_backfill_handles_days_without_data(make_app, fake):
    app = make_app()
    stats = app.backfill(D, days=3, pause=0)
    assert stats["trips"] == 0 and stats["empty"] > 0 and stats["errors"] == 0


def test_backfill_disabled_with_zero_days(make_app, fake):
    app = make_app(history_days=0)
    assert app.backfill(D) == {"days": 0, "empty": 0, "trips": 0, "errors": 0} and fake.calls == 0


# ---------------------------------------------------------------- stored history

def test_legacy_history_format_is_migrated(make_app, tmp_path):
    app = make_app()
    x = {"planned": "07:20", "delay": 3, "status": "delayed"}
    (tmp_path / "history.json").write_text(json.dumps({"2026-11-01": {"8000": x}}))
    assert app.load_hist() == {"morning": {"2026-11-01": {"8000": x}}}


def test_record_keeps_60_days_and_leaves_learned_trips_alone(make_app, tmp_path):
    app = make_app()
    app.save_trip("morning", rec(8000, "2026-01-01", 3, Tp=(1, 4)))
    x = {"id": "8000", "planned": "07:20", "delay": 0, "status": "on_time"}
    for i in range(70):
        app.record(date(2026, 1, 1) + timedelta(days=i), "morning", [x])
    h = app.load_hist()
    assert len(h["morning"]) == 60 and len(h["_trips"]["morning"]) == 1
    assert not (tmp_path / "history.json.tmp").exists()


def test_history_view_shows_worst_usual_train(make_app):
    app = make_app()
    trains = [{"id": "a", "planned": "06:42", "delay": 0, "status": "on_time"},
              {"id": "b", "planned": "07:20", "delay": 8, "status": "delayed"}]
    app.record(D, "morning", trains)
    assert app.history_view("morning", "06:42")[0]["status"] == "on_time"
    assert app.history_view("morning")[0]["status"] == "delayed"


def test_corrupt_history_file_is_ignored(make_app, tmp_path):
    app = make_app()
    (tmp_path / "history.json").write_text("{not json")
    assert app.load_hist() == {} and app.trips_learned("morning") == []


# ---------------------------------------------------------------- Home Assistant sensor

def test_publish_sends_prediction_attributes(make_app, monkeypatch):
    app = make_app()
    sent = []
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: sent.append(req))
    f = {"status": "on_time", "planned": "07:20", "expected": "07:20", "delay": 0, "to": "Uppsala C",
         "likely_late": True, "prediction": {"delay": 5, "expected": "07:25", "observed": 3, "station": "Tierp",
                                              "stops_left": 4, "method": "default"}}
    app.publish(app.WORK_TRIPS[0], f)
    body = json.loads(sent[0].data)
    assert sent[0].full_url.endswith("sensor.morning_train")
    assert body["state"] == "on_time"
    a = body["attributes"]
    assert a["likely_late"] is True and a["predicted_delay_minutes"] == 5 and a["predicted_expected"] == "07:25"
    assert a["prediction_basis"] == "+3 min at Tierp, 4 stops away" and a["prediction_method"] == "default"


def test_publish_no_service_and_without_token(make_app, monkeypatch):
    app = make_app()
    sent = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: sent.append(req))
    app.publish(app.WORK_TRIPS[0], None)
    assert sent == []                              # not running inside Home Assistant
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")
    app.publish(app.WORK_TRIPS[0], None)
    body = json.loads(sent[0].data)
    assert body["state"] == "no_service" and body["attributes"]["likely_late"] is False
    assert body["attributes"]["predicted_delay_minutes"] is None


def test_publish_survives_home_assistant_errors(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")

    def boom(req, timeout):
        raise OSError("HA down")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    app.publish(app.WORK_TRIPS[0], None)   # must not raise


# ---------------------------------------------------------------- polling and web server

def test_refresh_reports_api_errors_without_crashing(make_app, fake):
    app = make_app()
    fake.fail = True
    app.refresh(NOW)
    assert "network down" in app.state["trips"]["morning"]["error"]
    assert app.state["updated"] == "07:05:00"


def test_refresh_on_day_off_switches_trips(make_app, fake, monkeypatch):
    app = make_app()
    published = []
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: published.append((tr["key"], f)))
    app.refresh(at(date(2026, 11, 28), "10:00"))
    assert ("morning", None) in published and ("evening", None) in published


def test_active_window(make_app):
    app = make_app()
    assert app.active(at(D, "06:15")) and app.active(at(D, "16:30"))
    assert not app.active(at(D, "12:00")) and not app.active(at(D, "03:00"))


@pytest.fixture
def server(make_app, fake):
    app = make_app(usual_departure="07:20")
    fake.train(8000, D, SOUTH, actual={"Gä": 2, "Tp": 3})
    app.refresh(NOW)

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW
    app.datetime = Frozen
    srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield app, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_status_endpoint(server):
    app, url = server
    d = json.load(urllib.request.urlopen(url + "/api/status"))
    assert d["mode"] == "workday" and d["default"] == "morning"
    m = d["trips"]["morning"]
    assert m["focus"]["id"] == "8000" and m["focus"]["likely_late"] is True
    assert m["route"]["prediction"]["expected"] == "07:25"
    assert set(d["trips"]) == {"morning", "evening"}


def test_index_page_is_served_via_ingress_path(server):
    app, url = server
    html = urllib.request.urlopen(url + "/api/hassio_ingress/abc/").read().decode()
    assert "<title>Morning Train</title>" in html


# ---------------------------------------------------------------- the web page itself (needs Playwright)

@pytest.fixture
def browser():
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:
            pytest.skip(f"no browser available: {e}")
        yield b
        b.close()


def render(browser, data):
    """Open index.html with `data` as the API response and return (visible text, JS errors)."""
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/status", lambda r: r.fulfill(status=200, content_type="application/json",
                                                      body=json.dumps(data)))
    page.route("http://test/", lambda r: r.fulfill(status=200, content_type="text/html",
                                                   body=open(_index()).read()))
    page.goto("http://test/")
    page.wait_for_timeout(300)
    text = page.inner_text("main")
    page.close()
    return text, errors


def _index():
    import os
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "index.html")


def test_page_shows_likely_late(server, browser):
    app, url = server
    data = json.load(urllib.request.urlopen(url + "/api/status"))
    text, errors = render(browser, data)
    assert errors == []
    assert "Likely ~5 min late" in text and "~07:25" in text
    assert "+3 min at Tierp" in text and "Trafikverket still says on time" in text
    assert "likely ~07:25" in text and "likely +5 min" in text


@pytest.mark.parametrize("case", ["cancelled", "no_trains", "error", "dayoff"])
def test_page_renders_edge_cases_without_errors(server, browser, case):
    app, url = server
    d = json.load(urllib.request.urlopen(url + "/api/status"))
    m = d["trips"]["morning"]
    if case == "cancelled":
        m["focus"].update(status="cancelled", likely_late=False, prediction=None)
        m["route"] = None
    elif case == "no_trains":
        m.update(focus=None, trains=[], route=None)
    elif case == "error":
        m.update(focus=None, trains=[], route=None, error="URLError: timed out")
    else:
        d.update(mode="dayoff", day_label="Saturday", default="morning")
    text, errors = render(browser, d)
    assert errors == []
    expect = {"cancelled": "Cancelled", "no_trains": "No trains found",
              "error": "Can’t reach Trafikverket", "dayoff": "Saturday"}[case]
    assert expect in text


# ---------------------------------------------------------------- 1.3.1 fixes

def test_day_off_tabs_are_named_after_configured_stations(make_app):
    app = make_app()
    assert [t["label"] for t in app.OFF_TRIPS] == ["To Uppsala", "To Gävle"]
    app2 = make_app(to_station="Malmö C", evening_to_station="Hässleholm C")
    assert [t["label"] for t in app2.OFF_TRIPS] == ["To Malmö", "To Hässleholm"]
    assert app2.short("Knivsta") == "Knivsta"


def test_timeline_labels_do_not_overlap(server, browser):
    app, url = server
    d = json.load(urllib.request.urlopen(url + "/api/status"))
    m = d["trips"]["morning"]
    base = m["trains"][0]
    # eight trains 10 minutes apart in a 90-minute window: labels would collide
    m["trains"] = [dict(base, id=str(9000 + i), planned=f"06:{30 + 10 * i:02d}" if i < 3 else f"07:{10 * (i - 3):02d}",
                        minutes=390 + 10 * i) for i in range(8)]
    m["focus"] = m["trains"][4]
    m["route"] = None
    page = browser.new_page()
    page.route("**/api/status", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(d)))
    page.route("http://test/", lambda r: r.fulfill(status=200, content_type="text/html", body=open(_index()).read()))
    page.goto("http://test/")
    page.wait_for_timeout(300)
    boxes = page.eval_on_selector_all(".strip .dot:not(.now) span", "els => els.map(e => e.getBoundingClientRect()).map(r => [r.left, r.right])")
    focus_label = page.inner_text(".strip .dot.now span")
    page.close()
    assert focus_label == m["focus"]["planned"]           # your train's time is always shown
    assert 0 < len(boxes) < 7                             # some labels hidden to make room
    for (l1, r1), (l2, r2) in zip(boxes, boxes[1:]):
        assert r1 <= l2                                   # no two visible labels overlap

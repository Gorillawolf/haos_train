"""Tests for 1.9.3: calmer pushes (one alert attribute that only changes when a push is worth it), accuracy of the
first estimate per distance and of the pushes themselves, and catch-up in the per-stop fallback."""
from datetime import timedelta

import pytest

from conftest import SOUTH, at, shift
from test_app import D, server, browser  # noqa: F401
from test_disruptions_and_mqtt import page_with  # noqa: F401


def mk(i, hm, delay=0, status=None, departed=False, p=None, likely=False, track=None, changed=False):
    return {"id": i, "planned": hm, "minutes": int(hm[:2]) * 60 + int(hm[3:]), "delay": delay,
            "expected": hm, "status": status or ("delayed" if delay >= 2 else "on_time"), "departed": departed,
            "prediction": p, "likely_late": likely, "to": "Uppsala C", "track": track, "track_changed": changed,
            "previous_track": "2" if changed else None}


def pred(d, rng=None):
    return {"delay": d, "range": rng, "method": "same_train", "samples": 8, "confidence": None}


@pytest.fixture
def run(make_app):
    app = make_app(usual_departure="07:20", delay_threshold_minutes=2)
    tr = next(t for t in app.WORK_TRIPS if t["key"] == "morning")
    clock = {"t": 1_000_000.0}
    app._alert_clock = lambda: clock["t"]

    def step(hm_, x, minutes=1):
        clock["t"] += 60 * minutes
        return app.alert_step(tr, [x], x, at(D, hm_))
    return app, step, clock


def kinds(alerts):
    out, last = [], None
    for a in alerts:
        if a and a["id"] != last:
            out.append((a["kind"], a.get("minutes")))
            last = a["id"]
    return out


def test_small_ups_and_downs_send_nothing(run):
    app, step, _ = run
    seen = []
    for i, d in enumerate([5, 4, 5, 3, 5, 4, 6, 5]):           # estimate wobbling between stations
        x = mk("8000", "07:20", p=pred(d), likely=True)
        seen.append(step(f"06:{40 + i}", x))
    assert kinds(seen) == [("predicted", 4)]                   # one push, at the level that held


def test_estimate_must_hold_two_polls(run):
    app, step, _ = run
    a1 = step("06:40", mk("8000", "07:20", p=pred(5), likely=True))
    assert a1 is None                                          # one reading is not enough
    a2 = step("06:41", mk("8000", "07:20"))                    # gone again
    a3 = step("06:42", mk("8000", "07:20", p=pred(5), likely=True))
    assert a2 is None and a3 is None


def test_escalates_only_by_step_and_rate_limited(run):
    app, step, clock = run
    seq = []
    for i, d in enumerate([3, 3, 5, 7, 8, 8, 9, 13, 13, 14]):
        seq.append(step(f"06:{30 + 3 * i}", mk("8000", "07:20", delay=d), minutes=3))   # Trafikverket's own delay
    assert kinds(seq) == [("delayed", 3), ("delayed", 8), ("delayed", 13)]


def test_rate_limit_holds_back_a_fast_jump(run):
    app, step, clock = run
    a = step("06:40", mk("8000", "07:20", delay=3))
    b = step("06:41", mk("8000", "07:20", delay=12), minutes=1)   # 1 min later: worse, but too soon
    c = step("06:46", mk("8000", "07:20", delay=12), minutes=5)
    assert kinds([a, b, c]) == [("delayed", 3), ("delayed", 12)] and b["id"] == a["id"]


def test_low_end_of_range_is_used(run):
    app, step, _ = run
    for hm_ in ("06:40", "06:41"):
        a = step(hm_, mk("8000", "07:20", p=pred(9, [6, 12]), likely=True))
    assert (a["kind"], a["minutes"]) == ("predicted", 6) and "~6 min" in a["title"]


def test_on_time_again_once_and_only_after_a_push(run):
    app, step, _ = run
    seq = [step("06:40", mk("8000", "07:20"))]
    assert seq == [None]                                        # never late: nothing
    seq += [step("06:41", mk("8000", "07:20", delay=4)), step("06:42", mk("8000", "07:20", delay=1)),
            step("06:43", mk("8000", "07:20", delay=1)), step("06:44", mk("8000", "07:20", delay=0)),
            step("06:45", mk("8000", "07:20", delay=0))]
    assert kinds(seq) == [("delayed", 4), ("recovered", None)]


def test_cancel_track_and_restart_safe(run, make_app):
    app, step, _ = run
    a = step("06:40", mk("8000", "07:20", status="cancelled"))
    b = step("06:41", mk("8000", "07:20", status="cancelled"))
    assert a["kind"] == "cancelled" and b["id"] == a["id"]     # once
    t = step("06:42", mk("8002", "07:20", track="3", changed=True))
    assert t["kind"] == "track" and "track 3" in t["title"] and "was track 2" in t["message"]
    app2 = make_app(usual_departure="07:20")                   # restart: same history file, nothing resent
    tr = next(x for x in app2.WORK_TRIPS if x["key"] == "morning")
    again = app2.alert_step(tr, [mk("8002", "07:20", track="3", changed=True)], None, at(D, "06:43"))
    assert again["id"] == t["id"]


def test_only_your_usual_trains(run):
    app, step, _ = run
    tr = next(t for t in app.WORK_TRIPS if t["key"] == "morning")
    other = mk("8004", "07:50", status="cancelled")
    assert app.alert_step(tr, [other], other, at(D, "07:30")) is None


def test_swedish_texts(make_app):
    app = make_app(usual_departure="07:20", language="sv")
    tr = next(t for t in app.WORK_TRIPS if t["key"] == "morning")
    a = app.alert_step(tr, [mk("8000", "07:20", delay=6)], None, at(D, "06:40"))
    assert a["title"] == "⚠️ 07:20 försenat 6 min"


def test_sensor_and_push_scoring_end_to_end(make_app, fake):
    app = make_app(usual_departure="07:20")
    fake.train(8000, D, SOUTH, actual={"Gä": 4, "Sk": 5})          # far away, late: an early estimate
    app.refresh(at(D, "06:50"))
    app.refresh(at(D, "06:51"))
    f = app.focus(app.state["trips"]["morning"]["trains"], at(D, "06:51"), "07:20")
    attrs = app.sensor_attributes(app.WORK_TRIPS[0], f)
    assert attrs["alert_kind"] == "predicted" and attrs["alert_train"] == "07:20" and attrs["alert_id"]
    pend = app.load_hist()["_pending"]["morning"][f"{D}:8000"]
    assert "far" in pend["h"]                                       # first estimate, 5+ stops away, kept
    first = pend["h"]["far"]["pred"]
    fake.ann.clear()
    fake.train(8000, D, SOUTH, actual={"Gä": 4, "Sk": 5, "Äk": 4, "Tp": 3, "Öb": 2, "Vhm": 2, "Sko": 2})
    app.refresh(at(D, "07:15"))
    pend = app.load_hist()["_pending"]["morning"][f"{D}:8000"]
    assert pend["h"]["far"]["pred"] == first                          # later estimates never replace it
    fake.ann.clear()
    fake.train(8000, D, SOUTH, actual={"Gä": 4, "Sk": 5, "Äk": 4, "Tp": 3, "Öb": 2, "Vhm": 2, "Sko": 2, "Sva": 2})
    app.refresh(at(D, "07:25"))
    a = app.state["trips"]["morning"]["accuracy"]
    assert a["trips"] == 1 and a["horizons"][0]["horizon"] == "far"
    assert a["push"]["sent"] == 1 and a["push"]["right"] == 1      # it did leave late (+2 >= threshold 2)


def test_accuracy_headline_uses_the_first_estimate(make_app):
    app = make_app()
    app.save_hist({"_accuracy": {"morning": {
        f"{D}:1": {"date": str(D), "pred": 2, "tv": 2, "final": 2, "method": "station", "stops": 2,
                   "h": {"far": {"pred": 5, "tv": 0, "method": "station"}, "near": {"pred": 2, "tv": 2, "method": "station"}}},
        f"{D}:2": {"date": str(D), "pred": 3, "tv": 0, "final": 3, "method": "station", "stops": 2}}}})   # pre-1.9.3 row
    a = app.accuracy("morning", D)
    assert a["trips"] == 2 and a["app_within_2"] == 50              # the +5 guess for a +2 train counts as wrong
    assert [(b["horizon"], b["trips"], b["app_within_2"]) for b in a["horizons"]] == [("far", 1, 0), ("near", 1, 100)]


def test_per_stop_fallback_learns_catch_up(make_app):
    app = make_app()
    recs = [{"id": str(i), "final": 1, "up": {"Tp": [5, 4]}} for i in range(6)]   # +5 four stops out -> +1 here
    p = app.predict("morning", "9999", "Gä", 6, 6, recs=recs)
    assert p["method"] == "per_stop" and p["per_stop"] == -1.0 and p["delay"] == 0


def test_page_shows_accuracy_by_distance_and_pushes(server, page_with):  # noqa: F811
    app, url = server
    import json
    import urllib.request
    d = json.load(urllib.request.urlopen(url + "/api/status"))
    d["trips"]["morning"]["accuracy"] = {
        "trips": 10, "days": 30, "app_within_2": 60, "tv_within_2": 30, "app_avg_error": 2.1, "tv_avg_error": 3.4,
        "horizons": [{"horizon": "far", "trips": 6, "app_within_2": 50, "tv_within_2": 20},
                     {"horizon": "near", "trips": 10, "app_within_2": 90, "tv_within_2": 60}],
        "push": {"sent": 5, "right": 4, "percent": 80, "close": 3}}
    text, errors = page_with(d)
    assert errors == []
    assert "5+ stops away" in text and "50% / 20%" in text and "4 of 5 right (80%)" in text

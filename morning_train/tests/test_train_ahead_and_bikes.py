"""Tests for 1.9.0: knock-on from the train ahead, confidence on estimates, trains that don't take bikes."""
import json
from datetime import timedelta

from conftest import SOUTH, at, shift
from test_app import D, server, browser  # noqa: F401  (shared fixtures)
from test_disruptions_and_mqtt import page_with, _status  # noqa: F401

AHEAD = shift(SOUTH, -30)          # the train 30 minutes before mine (07:20 -> 06:50 at Storvreta)


def _day(app, d, rows):
    """rows: [(planned, delay, status, ahead)] saved like record() does."""
    with app.HIST_LOCK:
        h = app.load_hist()
        h.setdefault("morning", {})[d.isoformat()] = {
            str(i): {"planned": p, "delay": dl, "status": st, **({"ahead": a} if a else {})}
            for i, (p, dl, st, a) in enumerate(rows)}
        app.save_hist(h)


def _history(app, late_days=5, calm_days=5):
    for i in range(late_days):            # ahead +8 -> mine +6
        _day(app, D - timedelta(days=i + 1), [("06:50", 8, "delayed", None), ("07:20", 6, "delayed", [8, 30])])
    for i in range(calm_days):            # ahead on time -> mine on time
        _day(app, D - timedelta(days=i + 20), [("06:50", 0, "on_time", None), ("07:20", 0, "on_time", [0, 30])])


# ---------------------------------------------------------------- knock-on

def test_mark_ahead(make_app):
    app = make_app()
    t = lambda i, p, dl=0, st="on_time": {"id": i, "planned": p, "minutes": int(p[:2]) * 60 + int(p[3:]), "delay": dl,
                                         "status": st, "departed": False}
    early, a, b, c = t("1", "06:20", 5), t("2", "06:50", 0, "cancelled"), t("3", "07:20", 2), t("4", "08:30")
    app.mark_ahead([a, b, c], [early])
    assert b["ahead"] == {"id": "1", "planned": "06:20", "delay": 5, "departed": False, "gap": 60}   # skips cancelled
    assert c["ahead"] is None                                                                        # 70 min: too far


def test_record_keeps_the_train_ahead(make_app, fake):
    app = make_app(usual_departure="07:20")
    fake.train(7998, D, AHEAD, est={"Sva": 8})
    fake.train(8000, D, SOUTH)
    app.refresh(at(D, "06:40"))
    day = app.load_hist()["morning"][D.isoformat()]
    assert day["8000"]["ahead"] == [8, 30] and "ahead" not in day["7998"]


def test_knock_on_statistics(make_app):
    app = make_app()
    _history(app)
    k = app.knock_on("morning", 8, D)
    assert k == {"samples": 5, "needed": 4, "late": 5, "typical": 6, "range": None}
    assert app.knock_on("morning", 1, D) is None
    assert app.knock_on("morning", 30, D)["samples"] == 0           # nothing that late before


def test_knock_on_uses_old_days_without_saved_ahead(make_app):
    app = make_app()
    for i in range(4):
        _day(app, D - timedelta(days=i + 1), [("06:50", 9, "delayed", None), ("07:20", 7, "delayed", None),
                                              ("09:00", 0, "on_time", None)])      # 100 min after: no pair
    assert app.ahead_pairs("morning", D).count((9, 7)) == 4 and len(app.ahead_pairs("morning", D)) == 4
    assert app.knock_on("morning", 9, D)["typical"] == 7


def test_late_train_ahead_warns_before_yours_starts(make_app, fake, monkeypatch):
    app = make_app(usual_departure="07:20")
    _history(app)
    fake.train(7998, D, AHEAD, actual={"Gä": 7, "Sk": 8}, est={"Sva": 8})
    fake.train(8000, D, SOUTH)                                        # not started, on time
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(at(D, "06:20"))
    m = sent["morning"]
    assert m["likely_late"] is True and m["prediction_method"] == "knock_on" and m["predicted_delay_minutes"] == 6
    assert m["predicted_expected"] == "07:26" and m["train_ahead"] == {"planned": "06:50", "delay": 8}
    assert m["prediction_basis"] == "The 06:50 ahead is +8 min; then this train is usually +6 min"
    pend = list(app.load_hist()["_pending"]["morning"].values())
    assert [(x["method"], x["pred"]) for x in pend] == [("knock_on", 6)]


def test_train_ahead_before_the_window_is_found(make_app, fake):
    app = make_app(window_start="07:00", usual_departure="07:20")
    _history(app)
    fake.train(7998, D, AHEAD, est={"Sva": 8})
    fake.train(8000, D, SOUTH)
    app.refresh(at(D, "06:20"))
    s = app.state["trips"]["morning"]
    assert [x["planned"] for x in s["trains"]] == ["07:20"]                       # 06:50 isn't shown...
    assert app.focus(s["trains"], at(D, "06:20"), "07:20")["ahead"]["planned"] == "06:50"   # ...but is known


def test_knock_on_while_still_learning(make_app, fake):
    app = make_app(usual_departure="07:20")
    _history(app, late_days=2)
    fake.train(7998, D, AHEAD, est={"Sva": 8})
    fake.train(8000, D, SOUTH)
    app.refresh(at(D, "06:20"))
    f = app.focus(app.state["trips"]["morning"]["trains"], at(D, "06:20"), "07:20")
    assert f["prediction"] is None and f["knock_on"]["samples"] == 2 and f["knock_on"]["typical"] is None


def test_on_time_train_ahead_changes_nothing(make_app, fake):
    app = make_app(usual_departure="07:20")
    _history(app)
    fake.train(7998, D, AHEAD)
    fake.train(8000, D, SOUTH)
    app.refresh(at(D, "06:20"))
    f = app.focus(app.state["trips"]["morning"]["trains"], at(D, "06:20"), "07:20")
    assert f["prediction"] is None and f["knock_on"] is None and f["ahead"]["delay"] == 0


# ---------------------------------------------------------------- confidence

def _acc(app, rows):
    with app.HIST_LOCK:
        h = app.load_hist()
        h.setdefault("_accuracy", {})["morning"] = {
            f"{i}": {"date": (D - timedelta(days=1)).isoformat(), "id": str(i), "pred": p, "tv": 0, "final": f,
                     "method": m, "stops": 3} for i, (m, p, f) in enumerate(rows)}
        app.save_hist(h)


def test_confidence_per_kind_of_estimate_or_overall(make_app):
    app = make_app()
    _acc(app, [("station", 5, 5)] * 8 + [("station", 5, 12)] * 2 + [("knock_on", 6, 6)] * 3 + [("knock_on", 6, 0)])
    assert app.confidence("morning", "station", D) == {"right": 8, "of": 10, "percent": 80, "trips": 10, "scope": "method"}
    c = app.confidence("morning", "knock_on", D)                      # only 4 of its own: all 14 together
    assert c["scope"] == "all" and c["trips"] == 14 and c["right"] == 8
    _acc(app, [("station", 5, 5)] * 4)
    assert app.confidence("morning", "station", D) is None


def test_sensor_shows_range_and_confidence(make_app, fake, monkeypatch):
    app = make_app(usual_departure="07:20")
    _history(app, late_days=7)
    for i in range(3):     # a wider spread so there is a range
        _day(app, D - timedelta(days=i + 10), [("06:50", 8, "delayed", None), ("07:20", 4 + 2 * i, "delayed", [8, 30])])
    _acc(app, [("knock_on", 6, 6)] * 8 + [("knock_on", 6, 12)] * 2)
    fake.train(7998, D, AHEAD, est={"Sva": 8})
    fake.train(8000, D, SOUTH)
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(at(D, "06:20"))
    m = sent["morning"]
    assert m["prediction_range"] == "6–6" or m["prediction_range"].count("–") == 1
    assert m["prediction_confidence_percent"] == 80
    assert m["prediction_confidence"].endswith("right 8 times out of 10")


def test_confidence_text_in_swedish(make_app):
    app = make_app(language="sv")
    p = {"range": [4, 8], "confidence": {"right": 8}}
    assert app.confidence_text(p) == "oftast 4–8 min, rätt 8 av 10 gånger"
    assert app.confidence_text({"range": [5, 5], "confidence": None}) is None


# ---------------------------------------------------------------- bikes

def test_no_bike_texts(make_app):
    app = make_app()
    note = lambda *t: app.bike_note({"OtherInformation": [{"Description": x} for x in t]})
    for yes in ("Ingen cykel", "INGEN CYKEL", "Inga cyklar", "Cykel ej tillåten", "Cyklar kan ej tas med", "No bikes",
                "Ingen cykelplats i dag"):
        assert note(yes) == yes, yes
    for no in ("Cykelplats finns", "Medtag cykel: boka plats", "Bistro", "Cykelvagn", "Ingen servering", ""):
        assert note(no) is None, no
    assert app.bike_note({"Deviation": [{"Description": "Ingen cykel"}]}) == "Ingen cykel"
    assert app.bike_note({"OtherInformation": ["x", None]}) is None


def test_usual_trains_without_bikes(make_app, fake, monkeypatch):
    app = make_app(usual_departure="06:50, 07:20")
    fake.train(7998, D, AHEAD, info=["Ingen cykel"])
    fake.train(8000, D, SOUTH, info=["Ingen cykel", "Bistro"])
    fake.train(8002, D, shift(SOUTH, 30), info=["Ingen cykel"])       # not one of mine
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(at(D, "06:20"))
    m = sent["morning"]
    assert m["no_bike_usual"] == ["06:50", "07:20"] and m["no_bike"] is True and m["bike_note"] == "Ingen cykel"


def test_departed_and_other_trains_dont_count(make_app, fake, monkeypatch):
    app = make_app(usual_departure="06:50, 07:20")
    fake.train(7998, D, AHEAD, actual={s: 0 for s, _ in AHEAD}, info=["Ingen cykel"])
    fake.train(8000, D, SOUTH)
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(at(D, "07:00"))
    assert sent["morning"]["no_bike_usual"] == [] and sent["morning"]["no_bike"] is False


def test_without_usual_departures_only_the_shown_train(make_app, fake, monkeypatch):
    app = make_app()
    fake.train(8000, D, SOUTH, info=["Ingen cykel"])
    fake.train(8002, D, shift(SOUTH, 30), info=["Ingen cykel"])
    sent = {}
    monkeypatch.setattr(app, "publish", lambda tr, f, running=True: sent.__setitem__(tr["key"], app.sensor_attributes(tr, f)))
    app.refresh(at(D, "06:20"))
    assert sent["morning"]["no_bike_usual"] == ["07:20"]


def test_bike_example_automation_is_valid_yaml():
    import pathlib, yaml
    a = yaml.safe_load((pathlib.Path(__file__).parents[2] / "examples" / "bike_notification.yaml").read_text())
    assert a["triggers"][0]["attribute"] == "no_bike_usual"
    assert set(a["triggers"][0]["entity_id"]) == {"sensor.morning_train", "sensor.evening_train"}


# ---------------------------------------------------------------- the page

def test_page_knock_on_confidence_and_bikes(server, page_with):
    app, url = server
    d = _status(url)
    f = d["trips"]["morning"]["focus"]
    f.update(likely_late=True, delay=0, no_bike=True, bike="Ingen cykel",
             ahead={"planned": "06:50", "delay": 8, "gap": 30},
             prediction={"delay": 6, "method": "knock_on", "samples": 9, "late": 7, "range": [4, 8],
                         "confidence": {"right": 8, "of": 10, "percent": 80}, "ahead": "06:50", "ahead_delay": 8,
                         "expected": "07:26", "per_stop": None, "station": None, "observed": None, "stops_left": None})
    d["trips"]["morning"]["trains"] = [dict(f)]
    text, errors = page_with(d)
    assert errors == []
    assert "Likely ~6 min late" in text and "usually 4–8 min · right 8 times out of 10" in text
    assert "The 06:50 train ahead is +8 min. When it is, this train usually ends up +6 min (late 7 of 9 times)." in text
    assert text.count("🚲 Ingen cykel") == 2                        # main card and the list


def test_page_train_ahead_while_learning_in_swedish(server, page_with):
    app, url = server
    d = _status(url)
    d["lang"] = "sv"
    d["trips"]["morning"]["focus"].update(ahead={"planned": "06:50", "delay": 8, "gap": 30},
                                          knock_on={"samples": 2, "needed": 4, "typical": None})
    text, errors = page_with(d)
    assert errors == [] and "🚆 Tåget före (06:50): +8 min · lär sig vad det betyder: 2 av 4 gånger hittills" in text


def test_every_option_has_a_label_in_english_and_swedish():
    import pathlib, yaml
    root = pathlib.Path(__file__).parents[1]
    cfg = yaml.safe_load((root / "config.yaml").read_text())
    for lang in ("en", "sv"):
        conf = yaml.safe_load((root / "translations" / f"{lang}.yaml").read_text())["configuration"]
        assert set(conf) == set(cfg["schema"]), lang
        assert all(v["name"] for v in conf.values())
    # the bus settings are always in the form, not hidden as unused optional options
    assert all(k in cfg["options"] for k in ("trafiklab_key", "bus_lines", "bus_stop", "bus_city_stop"))

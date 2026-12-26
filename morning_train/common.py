"""Settings, texts, the calendar and small helpers shared by every part of the app."""
import json
import os
import re
import threading
import urllib.request
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Stockholm")
DATA = os.environ.get("DATA_DIR", "/data")
O = json.load(open(os.path.join(DATA, "options.json")))
KEY, FROM = O["api_key"], O["from_station"]
THRESH = int(O.get("delay_threshold_minutes", 2))


def opt(k, d=""):
    return (str(O.get(k) or d)).strip()


LANG = opt("language", "en") if opt("language", "en") in ("en", "sv") else "en"
STR = {
    "en": {"morning": "Morning", "evening": "Evening", "to": "to {x}", "to_tab": "To {x}", "all_day": "all day",
           "not_started": "Hasn’t departed yet", "before": "Further up the line, near {x}",
           "arrived": "Arrived at {x}", "at": "At {x}", "between": "Between {a} and {b}",
           "stops_before": "{n} stop{s} before {x}", "at_now": "At {x} now",
           "basis": "{d:+d} min at {x}, {n} stops away", "sensor": "{x} train",
           "basis_outlook": "{c}: trains here usually end up +{d} min ({n} trips)",
           "wx_snow": "Snow", "wx_leaves": "Leaves on the line", "wx_cold": "Hard frost", "wx_wind": "Strong wind",
           "wx_rain": "Heavy rain", "all_trains": "All trains",
           "usually": "usually {a}–{b} min", "right": "right {n} times out of 10",
           "basis_knock": "The {x} ahead is +{d} min; then this train is usually +{n} min",
           "a_cancel": "❌ {t} is cancelled", "a_cancel_m": "The {t} from {f} to {x} is cancelled.",
           "a_next": "Next train {t}.", "a_bus": "Bus {b}.", "a_delay": "⚠️ {t} delayed {n} min",
           "a_delay_m": "Expected from {f} at {e}.", "a_pred": "🔮 {t} likely ~{n} min late",
           "a_pred_m": "Trafikverket still says {v}. Likely departure ~{e}.", "a_ontime": "on time",
           "a_ok": "✅ {t} on time again", "a_ok_m": "Departs {f} at {e}.", "a_track": "🔀 {t} leaves from track {x}",
           "a_track_m": "Track changed{w}.", "a_was": ", was track {x}", "a_dis": "🚧 Disruption: {x}",
           "a_dis_m": "May affect your {t}.",
           "o_best": "Fastest: {w} {d}, arrives {a}.", "o_bus": "bus {x}", "o_train": "train {x}",
           "months": "January February March April May June July August September October November December"},
    "sv": {"morning": "Morgon", "evening": "Kväll", "to": "mot {x}", "to_tab": "Mot {x}", "all_day": "hela dagen",
           "not_started": "Har inte avgått än", "before": "Längre upp längs linjen, nära {x}",
           "arrived": "Framme i {x}", "at": "Vid {x}", "between": "Mellan {a} och {b}",
           "stops_before": "{n} {s} före {x}", "at_now": "Vid {x} nu",
           "basis": "{d:+d} min vid {x}, {n} stationer bort", "sensor": "Tåg {x}",
           "basis_outlook": "{c}: tågen här brukar bli +{d} min ({n} resor)",
           "wx_snow": "Snö", "wx_leaves": "Lövhalka", "wx_cold": "Sträng kyla", "wx_wind": "Hård vind",
           "wx_rain": "Kraftigt regn", "all_trains": "Alla tåg",
           "usually": "oftast {a}–{b} min", "right": "rätt {n} av 10 gånger",
           "basis_knock": "Tåget {x} före är +{d} min; då brukar det här bli +{n} min",
           "a_cancel": "❌ {t} är inställt", "a_cancel_m": "Tåget {t} från {f} mot {x} är inställt.",
           "a_next": "Nästa tåg {t}.", "a_bus": "Buss {b}.", "a_delay": "⚠️ {t} försenat {n} min",
           "a_delay_m": "Beräknad avgång från {f} {e}.", "a_pred": "🔮 {t} troligen ~{n} min sen",
           "a_pred_m": "Trafikverket säger fortfarande {v}. Troligen avgång ~{e}.", "a_ontime": "i tid",
           "a_ok": "✅ {t} går i tid igen", "a_ok_m": "Avgång från {f} {e}.", "a_track": "🔀 {t} går från spår {x}",
           "a_track_m": "Spårändrat{w}.", "a_was": ", var spår {x}", "a_dis": "🚧 Trafikstörning: {x}",
           "a_dis_m": "Kan påverka ditt tåg {t}.",
           "o_best": "Snabbast: {w} {d}, framme {a}.", "o_bus": "buss {x}", "o_train": "tåg {x}",
           "months": "januari februari mars april maj juni juli augusti september oktober november december"},
}
DAY_SV = {"New Year’s Day": "Nyårsdagen", "Epiphany": "Trettondedag jul", "Good Friday": "Långfredagen",
          "Easter Sunday": "Påskdagen", "Easter Monday": "Annandag påsk", "May Day": "Första maj",
          "Ascension Day": "Kristi himmelsfärdsdag", "Whit Sunday": "Pingstdagen", "National Day": "Nationaldagen",
          "Midsummer Eve": "Midsommarafton", "Midsummer Day": "Midsommardagen", "All Saints’ Day": "Alla helgons dag",
          "Christmas Eve": "Julafton", "Christmas Day": "Juldagen", "Boxing Day": "Annandag jul",
          "New Year’s Eve": "Nyårsafton", "Saturday": "Lördag", "Sunday": "Söndag"}


def T(key, **kw):
    """A text in the configured language."""
    if key == "stops_before":
        n = kw["n"]
        kw["s"] = ("s" if n != 1 else "") if LANG == "en" else ("stationer" if n != 1 else "station")
    return STR[LANG].get(key, STR["en"][key]).format(**kw)


def day_name(label):
    return DAY_SV.get(label, label) if LANG == "sv" and label else label


UP, GAV = opt("to_station", "Uppsala C"), opt("evening_to_station", "Gävle C")
OFF_S, OFF_E = opt("dayoff_start", "00:00"), opt("dayoff_end", "23:59")
WORK_TRIPS = [
    {"key": "morning", "label": T("morning"), "sub": T("to", x=UP), "from": FROM, "to": UP,
     "start": opt("window_start", "06:30"), "end": opt("window_end", "08:00"),
     "usual": opt("usual_departure"), "before": 7},
    {"key": "evening", "label": T("evening"), "sub": T("to", x=GAV), "from": FROM, "to": GAV,
     "start": opt("evening_start", "16:00"), "end": opt("evening_end", "21:00"),
     "usual": opt("evening_usual_departure"), "before": 3},
]


def short(station):
    """'Uppsala C' -> 'Uppsala', for tab names."""
    return station[:-2] if station.endswith(" C") else station


OFF_TRIPS = [
    {"key": "to_uppsala", "label": T("to_tab", x=short(UP)), "sub": T("all_day"), "from": FROM, "to": UP,
     "start": OFF_S, "end": OFF_E, "usual": "", "before": 7},
    {"key": "to_gavle", "label": T("to_tab", x=short(GAV)), "sub": T("all_day"), "from": FROM, "to": GAV,
     "start": OFF_S, "end": OFF_E, "usual": "", "before": 3},
]
TRIPS = WORK_TRIPS + OFF_TRIPS
lock = threading.Lock()
state = {"trips": {t["key"]: {"trains": [], "route": None, "error": None, "disruptions": [], "nearby": [],
                              "weather": None, "report": [], "bus": None,
                              "accuracy": {"trips": 0}}
                   for t in TRIPS}, "updated": None}


def easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mo, da = divmod(h + l - 7 * m + 114, 31)
    return date(y, mo, da + 1)


def holidays(y):
    e, one = easter(y), timedelta(days=1)
    ms = date(y, 6, 20) + timedelta((5 - date(y, 6, 20).weekday()) % 7)
    ah = date(y, 10, 31) + timedelta((5 - date(y, 10, 31).weekday()) % 7)
    return {date(y, 1, 1): "New Year’s Day", date(y, 1, 6): "Epiphany", e - 2 * one: "Good Friday",
            e: "Easter Sunday", e + one: "Easter Monday", date(y, 5, 1): "May Day",
            e + 39 * one: "Ascension Day", e + 49 * one: "Whit Sunday", date(y, 6, 6): "National Day",
            ms - one: "Midsummer Eve", ms: "Midsummer Day", ah: "All Saints’ Day",
            date(y, 12, 24): "Christmas Eve", date(y, 12, 25): "Christmas Day",
            date(y, 12, 26): "Boxing Day", date(y, 12, 31): "New Year’s Eve"}


def day_off(d):
    """(is_day_off, label). Weekends and Swedish public holidays (plus the eves, which run Sunday-like service)."""
    h = holidays(d.year).get(d)
    if h:
        return True, h
    if d.weekday() >= 5:
        return True, d.strftime("%A")
    return False, None


def trips_for(d):
    return OFF_TRIPS if day_off(d)[0] else WORK_TRIPS


def hm(s):
    h, m = s.split(":")
    return dtime(int(h), int(m))


def t(s):
    return datetime.fromisoformat(s).astimezone(TZ) if s else None


def mins_between(a, b):
    return round((a - b).total_seconds() / 60)


def median(v):
    s = sorted(v)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def quantile(v, q):
    s = sorted(v)
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "morning-train-home-assistant-app"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def to_min(s):
    """"07:12" -> minutes after midnight."""
    return int(s[:2]) * 60 + int(s[3:5])


def _hm_dt(day, s):
    return datetime.combine(day, hm(s), TZ) if s else None


def _near(ref, s):
    """The "HH:MM" closest to `ref`: 00:15 seen from 23:50 is after midnight, not almost a day earlier."""
    if not s:
        return None
    return min((_hm_dt(ref.date() + timedelta(days=d), s) for d in (-1, 0, 1)), key=lambda x: abs(x - ref))


def _public(d):
    return {k: v for k, v in d.items() if not k.startswith("_")}


def supervisor(path, method="GET", body=None):
    """Call Home Assistant's Supervisor and return its JSON answer, or None when not running under Home Assistant."""
    tok = os.environ.get("SUPERVISOR_TOKEN")
    if not tok:
        return None
    req = urllib.request.Request(f"http://supervisor/{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def _core(method, path, body=None):
    return supervisor(f"core/api/{path}", method, body)


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def usual_list(usual):
    """ "6:42; 07:12" -> ["06:42", "07:12"] (same form as the timetable)."""
    out = []
    for u in (usual or "").replace(";", ",").split(","):
        m = re.match(r"^\s*(\d{1,2}):(\d\d)\s*$", u)
        if m:
            out.append(f"{int(m.group(1)):02d}:{m.group(2)}")
        elif u.strip():
            out.append(u.strip())
    return out


USUAL_SLACK = 3      # minutes a usual departure may differ from the timetable (which shifts a little now and then)


def usual_match(usual, planned, exact_first=True):
    """The departures in `planned` ("HH:MM") that are your usual ones: the exact time, or else the nearest within
    USUAL_SLACK minutes. exact_first=False takes every one within the slack (a month can hold both 07:38 and 07:39)."""
    planned, out = {p for p in planned if re.fullmatch(r"\d\d:\d\d", p)}, set()
    for u in usual_list(usual):
        if u in planned and exact_first:
            out.add(u)
        elif re.fullmatch(r"\d\d:\d\d", u):
            near = sorted((abs(to_min(p) - to_min(u)), p) for p in planned if abs(to_min(p) - to_min(u)) <= USUAL_SLACK)
            out.update(p for _, p in (near[:1] if exact_first else near))
    return out


def usual_missing(usual, trains):
    """Usual departures that match no train today (a changed timetable or a typo): they would never give an alert."""
    planned = [x["planned"] for x in trains]
    return [u for u in usual_list(usual) if not usual_match(u, planned)] if trains else []


def focus(trains, now, usual=""):
    """The train to show. With usual departures (e.g. "06:42,07:12"), follow the first of them that hasn't left yet;
    once they have all left, move on to the next train in the window that hasn't left (missed yours, or going later).
    After the last train of the window has left, keep showing it."""
    if not trains:
        return None
    cur = now.hour * 60 + now.minute

    def upcoming(pool):
        return next((x for x in pool if not x["departed"] and x["minutes"] + x["delay"] >= cur - 1), None)
    picks = usual_match(usual, [x["planned"] for x in trains])
    mine = [x for x in trains if x["planned"] in picks]
    return upcoming(mine) or upcoming(trains) or trains[-1]

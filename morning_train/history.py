"""What the app remembers in /data/history.json, and the reports made from it."""
import json
import os
import re
import threading
from datetime import datetime

from common import DATA, O, T, TZ, _num, usual_match

HIST = os.path.join(DATA, "history.json")
MAX_TRIPS = int(O.get("learned_trips_max", 1000) or 1000)  # learned trips kept per trip type
HIST_LOCK = threading.RLock()


def save_hist(h):
    tmp = HIST + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(h, fh)
        fh.flush()
        os.fsync(fh.fileno())        # a power cut must never leave a half-written history behind
    os.replace(tmp, HIST)


def save_trip(key, rec):
    """Store a learned trip. Returns False if it was already known."""
    with HIST_LOCK:
        h = load_hist()
        g = h.setdefault("_trips", {}).setdefault(key, {})
        sid = f"{rec['date']}:{rec['id']}"
        if sid in g:
            return False
        g[sid] = rec
        for k in sorted(g)[:-MAX_TRIPS]:
            del g[k]
        save_hist(h)
        return True


def trips_learned(key):
    return list(read_hist().get("_trips", {}).get(key, {}).values())


def _fold(months, day, trains):
    m = months.setdefault(day[:7], {})
    for x in trains.values():
        r = m.setdefault(x["planned"], {"n": 0, "on_time": 0, "delayed": 0, "cancelled": 0, "delay_sum": 0, "max": 0})
        r["n"] += 1
        r[x["status"]] = r.get(x["status"], 0) + 1
        if x["status"] != "cancelled":
            r["delay_sum"] += x["delay"]
            r["max"] = max(r["max"], x["delay"])


def _stats(rows):
    tot = {"n": 0, "on_time": 0, "delayed": 0, "cancelled": 0, "delay_sum": 0, "max": 0}
    for r in rows:
        for k in tot:
            tot[k] = max(tot[k], r.get(k, 0)) if k == "max" else tot[k] + r.get(k, 0)
    n, ran = tot["n"], tot["n"] - tot["cancelled"]
    return {"trips": n, "on_time_pct": round(100 * tot["on_time"] / n) if n else None,
            "avg_delay": round(tot["delay_sum"] / ran, 1) if ran else None,
            "cancelled": tot["cancelled"], "max_delay": tot["max"]}


def month_label(m):
    return f'{T("months").split()[int(m[5:]) - 1].capitalize()} {m[:4]}'


def monthly_report(key, usual, today, months=6):
    """Punctuality per month for finished days: your usual departures one by one, and all of them together."""
    h = read_hist()
    per = json.loads(json.dumps(h.get("_months", {}).get(key, {})))
    for d, trains in h.get(key, {}).items():
        if d < today.isoformat():
            _fold(per, d, trains)
    out = []
    for m in sorted(per, reverse=True)[:months]:
        rows = per[m]
        picks = usual_match(usual, rows, exact_first=False)
        mine = {p: r for p, r in rows.items() if p in picks}
        out.append({"month": m, "label": month_label(m),
                    "all": _stats(list((mine or rows).values())),
                    "scope": "usual" if mine else "all",
                    "departures": [{"planned": p, **_stats([r])} for p, r in sorted(mine.items())]})
    return out


_DAY = re.compile(r"\d{4}-\d\d-\d\d$")
_STATUS = ("on_time", "delayed", "cancelled")


def _clean_hist(h):
    """Keep only well-formed entries, so a damaged or hand-edited file can't break the page or the learning."""
    if not isinstance(h, dict):
        return {}
    if h and all(isinstance(k, str) and _DAY.match(k) for k in h):
        h = {"morning": h}                                            # 1.0 format
    out = {}
    for k, v in h.items():
        if not isinstance(k, str) or not isinstance(v, dict):
            continue
        if k == "_trips":
            out[k] = {key: {i: r for i, r in g.items()
                            if isinstance(r, dict) and _num(r.get("final")) and isinstance(r.get("up"), dict)
                            and isinstance(r.get("date"), str)
                            and all(isinstance(u, list) and len(u) == 2 and _num(u[0]) and _num(u[1])
                                    for u in r["up"].values())
                            and isinstance(r.get("wx", []), list)}
                      for key, g in v.items() if isinstance(g, dict)}
        elif k == "_months":
            out[k] = {key: {m: {p: r for p, r in rows.items() if isinstance(r, dict)
                                and all(_num(r.get(f)) for f in ("n", "on_time", "delayed", "cancelled", "delay_sum", "max"))}
                            for m, rows in g.items() if isinstance(rows, dict)}
                      for key, g in v.items() if isinstance(g, dict)}
        elif k == "_weather":
            out[k] = {hr: fl for hr, fl in v.items() if isinstance(fl, list) and all(isinstance(x, str) for x in fl)}
        elif k in ("_pending", "_accuracy"):
            out[k] = {key: {i: r for i, r in g.items() if isinstance(r, dict) and isinstance(r.get("date"), str)}
                      for key, g in v.items() if isinstance(g, dict)}
        elif k.startswith("_"):
            out[k] = v
        else:
            out[k] = {d: {i: x for i, x in trains.items()
                          if isinstance(x, dict) and isinstance(x.get("planned"), str)
                          and x.get("status") in _STATUS and _num(x.get("delay"))}
                      for d, trains in v.items() if isinstance(d, str) and _DAY.match(d) and isinstance(trains, dict)}
    return out


_read_cache = {"sig": None, "h": {}}


def read_hist():
    """History for reading only (never modify it): parsed once per change of the file instead of on every lookup.
    Writers use load_hist(), which gives them their own copy."""
    try:
        st = os.stat(HIST)
        key = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return {}
    if _read_cache["sig"] != key:
        _read_cache["h"] = load_hist()
        _read_cache["sig"] = key
    return _read_cache["h"]


def load_hist():
    try:
        with open(HIST) as fh:
            raw = fh.read()
    except FileNotFoundError:
        return {}
    except OSError as e:
        print("history: can't read", e)
        return {}
    try:
        return _clean_hist(json.loads(raw))
    except ValueError:
        # Keep the damaged file for inspection instead of silently starting over on top of it.
        bad = f"{HIST}.broken-{datetime.now(TZ):%Y%m%d-%H%M%S}"
        try:
            os.replace(HIST, bad)
            print(f"history: {HIST} was damaged and is kept as {bad}; starting a new history")
        except OSError:
            pass
        return {}


def record(day, key, trains):
    """Save today's trains in the day-by-day history. Only a change is written: this runs every minute."""
    rows = {x["id"]: {"planned": x["planned"], "delay": x["delay"], "status": x["status"],
                      **({"ahead": [x["ahead"]["delay"], x["ahead"]["gap"]]} if x.get("ahead") else {})}
            for x in trains}
    with HIST_LOCK:
        if read_hist().get(key, {}).get(day.isoformat()) == rows:
            return
        h = load_hist()
        h.setdefault(key, {})[day.isoformat()] = rows
        for k in list(h):
            if k.startswith("_"):
                continue
            for d in sorted(h[k])[:-60]:        # older days live on as monthly totals for the report
                _fold(h.setdefault("_months", {}).setdefault(k, {}), d, h[k][d])
                del h[k][d]
            mo = h.get("_months", {}).get(k, {})
            for m in sorted(mo)[:-36]:
                del mo[m]
        save_hist(h)


def history_view(key, usual=""):
    h, rows = read_hist().get(key, {}), []
    for d in sorted(h)[-14:]:
        ts = list(h[d].values())
        order = {"cancelled": 2, "delayed": 1, "on_time": 0}
        picks = usual_match(usual, [x["planned"] for x in ts])
        mine = [x for x in ts if x["planned"] in picks]
        pick = max(mine or ts, key=lambda x: (order[x["status"]], x["delay"])) if (mine or ts) else None
        rows.append({"date": d, **(pick or {"status": "none", "delay": 0})})
    return rows

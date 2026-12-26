"""Decides what is worth a push notification."""
import json
import time
from datetime import date, datetime, timedelta

from common import O, T, THRESH, hm, usual_list, usual_match
from history import HIST_LOCK, load_hist, read_hist, save_hist
from predict import confidence_text

ALERT_STEP = int(O.get("alert_step_minutes", 5) or 5)   # push again only when it gets this much worse
ALERT_GAP = 300                                          # at most one delay push per trip every 5 minutes
ALERT_HOLD = 2                                           # an estimate must hold for 2 polls before it's pushed


def _alert_clock():
    return time.time()


def _alert_text(kind, tr, x, n, trains, extra):
    t, frm = x["planned"], tr["from"]
    if kind == "cancelled":
        nxt = next((y for y in trains if y["minutes"] > x["minutes"] and y["status"] != "cancelled"
                    and not y["departed"]), None)
        tail = extra["bus"] if extra.get("bus") else (T("a_next", t=nxt["expected"]) if nxt else "")
        return T("a_cancel", t=t), (T("a_cancel_m", t=t, f=frm, x=x["to"]) + " " + tail).strip()
    if kind == "delayed":
        return T("a_delay", t=t, n=n), T("a_delay_m", f=frm, e=x["expected"])
    if kind == "predicted":
        p = x.get("prediction") or {}
        basis = extra.get("basis") or ""
        conf = confidence_text(p)
        v = T("a_ontime") if x["delay"] < 1 else f"+{x['delay']} min"
        e = (datetime.combine(date.today(), hm(t)) + timedelta(minutes=n)).strftime("%H:%M")
        return T("a_pred", t=t, n=n), " ".join(b for b in (basis + (f" ({conf})" if conf else "") + "." if basis else "",
                                                          T("a_pred_m", v=v, e=e)) if b)
    if kind == "recovered":
        return T("a_ok", t=t), T("a_ok_m", f=frm, e=x["expected"])
    if kind == "track":
        was = T("a_was", x=x["previous_track"]) if x.get("previous_track") else ""
        return T("a_track", t=t, x=x["track"]), T("a_track_m", w=was)
    return T("a_dis", x=extra["header"]), extra.get("description") or T("a_dis_m", t=t)


def alert_step(tr, trains, f, now, dis=(), bus=None, basis=None):
    """Decide whether anything happened that is worth a push, and remember it (survives restarts).

    Per train you travel on (your usual departures, or the shown train when none are set):
      - cancelled, a track change and a new disruption: pushed at once, once each
      - late: Trafikverket's delay, or the app's estimate using the low end of its usual range (it moves less);
        the first push when it reaches your threshold, then only when it is ALERT_STEP min worse than the last
        push, never for small ups and downs; an estimate must hold for ALERT_HOLD polls in a row first, and delay
        pushes are at most one per ALERT_GAP seconds
      - "on time again": once, only after a push, when it has been under the threshold for ALERT_HOLD polls
    At most one push per poll (the most important); the rest follow on the next polls.
    Returns the current alert {id, kind, train, title, message, time} (the newest one sent today) or None."""
    day = now.date().isoformat()
    picks = usual_match(tr["usual"], [x["planned"] for x in trains])
    mine = [x for x in trains if (x["planned"] in picks if usual_list(tr["usual"]) else (f is not None and x["id"] == f["id"]))]
    with HIST_LOCK:
        h = load_hist()
        st = h.setdefault("_alerts", {}).get(tr["key"])
        if not st or st.get("date") != day:
            st = {"date": day, "trains": {}, "seq": 0, "last": None, "last_delay_push": 0, "dis": []}
        before = json.dumps(st, sort_keys=True)
        cands = []                        # (priority, kind, train, minutes, extra)
        for x in mine:
            if x["departed"] and x["status"] != "cancelled":
                continue
            s = st["trains"].setdefault(str(x["id"]), {"level": 0, "seen": [], "ok": 0, "cancel": False,
                                                       "tracks": [], "recovered": False})
            if x["status"] == "cancelled":
                if not s["cancel"]:
                    cands.append((0, "cancelled", x, 0, {"bus": bus}))
                continue
            if x.get("track_changed") and x.get("track") and x["track"] not in s["tracks"]:
                cands.append((2, "track", x, 0, {}))
            p = x.get("prediction") if x.get("likely_late") else None
            est = None
            if p:
                low = p["range"][0] if p.get("range") else p["delay"]
                est = max(THRESH, min(p["delay"], low))
            confirmed = x["delay"] if x["delay"] >= THRESH else None
            m = max(confirmed or 0, est or 0)
            s["seen"] = (s["seen"] + [m])[-ALERT_HOLD:]
            if m >= THRESH:
                s["ok"] = 0
                held = len(s["seen"]) >= ALERT_HOLD and min(s["seen"]) >= THRESH
                kind = "delayed" if confirmed else "predicted"
                # the level to push is what has held (the smaller of the last polls), unless Trafikverket says so
                lvl = m if confirmed else min(s["seen"])
                due = _alert_clock() - st["last_delay_push"] >= ALERT_GAP
                if s["level"] == 0 and (confirmed or held):
                    cands.append((1, kind, x, lvl, {"basis": basis if x is f else None}))
                elif s["level"] and lvl >= s["level"] + ALERT_STEP and (confirmed or held) and due:
                    cands.append((1, kind, x, lvl, {"basis": basis if x is f else None}))
            elif s["level"]:
                s["ok"] += 1
                if s["ok"] >= ALERT_HOLD and not s["recovered"]:
                    cands.append((3, "recovered", x, 0, {}))
        if f is not None and dis:
            d = dis[0]
            if d["header"] not in st["dis"] and any(x is f or x["id"] == f["id"] for x in mine):
                cands.append((4, "disruption", f, 0, {"header": d["header"], "description": d.get("description")}))
        if cands:
            _, kind, x, n, extra = sorted(cands, key=lambda c: c[0])[0]
            s = st["trains"].get(str(x["id"]))
            if kind == "cancelled":
                s["cancel"] = True
            elif kind == "track":
                s["tracks"].append(x["track"])
            elif kind in ("delayed", "predicted"):
                s["level"], s["recovered"] = n, False
                st["last_delay_push"] = _alert_clock()
                if kind == "predicted":
                    ps = h.setdefault("_push_pending", {}).setdefault(tr["key"], {})
                    ps.setdefault(f"{day}:{x['id']}", {"date": day, "id": str(x["id"]), "minutes": n})
            elif kind == "recovered":
                s["level"], s["recovered"], s["ok"] = 0, True, 0
            elif kind == "disruption":
                st["dis"].append(extra["header"])
            title, msg = _alert_text(kind, tr, x, n, trains, extra)
            st["seq"] += 1
            st["last"] = {"id": f"{day}:{tr['key']}:{st['seq']}", "kind": kind, "train": x["planned"],
                          "minutes": n or None, "title": title, "message": msg, "time": now.strftime("%H:%M")}
        if json.dumps(st, sort_keys=True) != before:
            h["_alerts"][tr["key"]] = st
            save_hist(h)
        return st["last"]


def settle_pushes(key, day, trains):
    """Score "likely late" pushes once the train has left: was it really late (and about that late)?"""
    pend = read_hist().get("_push_pending", {}).get(key, {})
    done = [x for x in trains if x["departed"] and x["status"] != "cancelled" and f"{day.isoformat()}:{x['id']}" in pend]
    if not done:
        return
    with HIST_LOCK:
        h = load_hist()
        pend = h.setdefault("_push_pending", {}).setdefault(key, {})
        sc = h.setdefault("_push_score", {}).setdefault(key, {})
        for x in done:
            v = pend.pop(f"{day.isoformat()}:{x['id']}", None)
            if v:
                sc[f"{day.isoformat()}:{x['id']}"] = {**v, "final": x["delay"]}
        cut = (day - timedelta(days=2)).isoformat()
        for k in [k for k, v in pend.items() if v["date"] < cut]:
            del pend[k]
        for k in sorted(sc)[:-500]:
            del sc[k]
        save_hist(h)

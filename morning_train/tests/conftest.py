"""Test helpers: a fake Trafikverket API and a fresh copy of the app for every test."""
import glob
import importlib
import json
import os
import re
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

TZ = ZoneInfo("Europe/Stockholm")
ADDON = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Southbound Upptåget, Gävle -> Uppsala, through Storvreta
STATIONS = {"Gävle C": "Gä", "Skutskär": "Sk", "Älvkarleby": "Äk", "Tierp": "Tp", "Örbyhus": "Öb",
            "Vattholma": "Vhm", "Skyttorp": "Sko", "Storvreta": "Sva", "Uppsala C": "U"}
COUNTY = {"Gä": 21, "Sk": 3, "Äk": 3, "Tp": 3, "Öb": 3, "Vhm": 3, "Sko": 3, "Sva": 3, "U": 3}
SOUTH = [("Gä", "06:30"), ("Sk", "06:42"), ("Äk", "06:48"), ("Tp", "07:00"), ("Öb", "07:07"),
         ("Vhm", "07:12"), ("Sko", "07:16"), ("Sva", "07:20"), ("U", "07:30")]


def at(day, hm, add=0):
    h, m = map(int, hm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=TZ) + timedelta(minutes=add)


def shift(seq, minutes):
    """The same stops, `minutes` later (for building several trains on one line)."""
    out = []
    for loc, hm in seq:
        h, m = map(int, hm.split(":"))
        tot = h * 60 + m + minutes
        out.append((loc, f"{tot // 60:02d}:{tot % 60:02d}"))
    return out


class FakeTrafikverket:
    """Answers the XML queries the app sends, from an in-memory list of announcements."""

    def __init__(self):
        self.ann = []
        self.messages = []
        self.calls = 0
        self.fail = False
        self.weather = []          # [(datetime, {parameter: value})] served as SMHI's snow1g point forecast
        self.weather_urls = []
        self.weather_fail = False
        self.tl = FakeTrafiklab()

    def hour(self, when, **data):
        """Add one forecast hour, e.g. hour(at(D, "07:00"), air_temperature=-2, symbol_code=26)."""
        self.weather.append((when, {"air_temperature": 1.0, "wind_speed": 3.0, "wind_speed_of_gust": 6.0,
                                    "precipitation_amount_mean": 0.0, "relative_humidity": 80, "symbol_code": 3,
                                    **data}))

    def smhi(self, url):
        self.weather_urls.append(url)
        if self.weather_fail:
            raise OSError("SMHI down")
        from datetime import timezone
        return {"timeSeries": [{"time": w.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "data": d}
                               for w, d in self.weather]}

    def train(self, ident, day, seq=SOUTH, actual=None, est=None, dest="U", canceled=False, product="Upptåget",
              info=None):
        """Add one train. actual/est: {station: minutes late} for TimeAtLocation / EstimatedTimeAtLocation."""
        actual, est = actual or {}, est or {}
        for i, (loc, hm) in enumerate(seq):
            for act in ("Ankomst", "Avgang"):
                if (i == 0 and act == "Ankomst") or (i == len(seq) - 1 and act == "Avgang"):
                    continue
                x = {"AdvertisedTrainIdent": str(ident), "LocationSignature": loc, "ActivityType": act,
                     "AdvertisedTimeAtLocation": at(day, hm).isoformat(), "Advertised": True,
                     "ToLocation": [{"LocationName": dest}], "ProductInformation": [{"Description": product}]}
                if canceled:
                    x["Canceled"] = True
                if info:
                    x["OtherInformation"] = [{"Code": f"ONA{n:03d}", "Description": d} for n, d in enumerate(info)]
                if loc in actual:
                    x["TimeAtLocation"] = at(day, hm, actual[loc]).isoformat()
                if loc in est:
                    x["EstimatedTimeAtLocation"] = at(day, hm, est[loc]).isoformat()
                self.ann.append(x)

    def message(self, header, affected, start, end=None, county=3, deleted=False, desc="", updated=None, informed=True,
                expected_end=None, state=1, section=None):
        """Add an ongoing rail event (OperativeEvent 1.0, ols.open) affecting the given station signatures.
        The shape follows a real capture from the live API."""
        upd = (updated or start).isoformat()
        impact = {"Id": f"TRI_{len(self.messages)}", "StartDateTime": start.isoformat(),
                  "SelectedSection": [{"SectionLocation": [
                      {"Signature": a, "Affected": informed, "LocationOrder": n} for n, a in enumerate(affected, 1)]}]}
        if header or desc:
            impact["PublicMessage"] = {"Header": header, "Description": desc, "ModifiedDateTime": upd}
        if expected_end:
            impact["EndDateTime"] = expected_end.isoformat()
        m = {"OperativeEventId": f"O{len(self.messages)}", "CountyNo": [county], "EventState": state,
             "EventType": {"Description": "Signalfel", "EventTypeCode": "1"}, "StartDateTime": start.isoformat(),
             "ModifiedDateTime": upd, "Deleted": deleted, "TrafficImpact": [impact]}
        if section:
            m["EventSection"] = [{"FromLocation": {"Signature": section[0]}, "ToLocation": {"Signature": section[1]}}]
        if end:
            m["EndDateTime"] = end.isoformat()
        self.messages.append(m)

    def query(self, xml):
        self.calls += 1
        if self.fail:
            raise OSError("network down")
        if 'objecttype="TrainStation"' in xml:
            names = re.findall(r'name="AdvertisedLocationName" value="([^"]+)"', xml)
            sigs = re.findall(r'name="LocationSignature" value="([^"]+)"', xml)
            rows = [{"AdvertisedLocationName": n, "LocationSignature": s, "CountyNo": [COUNTY[s]],
                     "Geometry": {"WGS84": f"POINT (17.{i}5 60.{i}5)"}}
                    for i, (n, s) in enumerate(STATIONS.items()) if n in names or s in sigs]
            return {"TrainStation": rows}
        if 'objecttype="TrainMessage"' in xml:      # retired by Trafikverket in September 2025
            raise RuntimeError("ObjectType 'TrainMessage' does not exists.")
        if 'objecttype="OperativeEvent"' in xml:
            if 'namespace="ols.open"' not in xml:   # the live API needs the namespace for this type
                raise RuntimeError("ObjectType 'OperativeEvent' does not exists.")
            wanted = {int(c) for c in re.findall(r'name="CountyNo" value="(\d+)"', xml)}
            only_on = '<EQ name="EventState" value="1"/>' in xml
            return {"OperativeEvent": [m for m in self.messages
                                       if wanted & set(m["CountyNo"]) and (not only_on or m["EventState"] == 1)]}
        eq = dict(re.findall(r'<EQ name="(\w+)" value="([^"]*)"/>', xml))
        gte = re.search(r'<GTE name="AdvertisedTimeAtLocation" value="([^"]+)"/>', xml)
        lte = re.search(r'<LTE name="AdvertisedTimeAtLocation" value="([^"]+)"/>', xml)
        lo = datetime.fromisoformat(gte.group(1)) if gte else None
        hi = datetime.fromisoformat(lte.group(1)) if lte else None
        out = []
        for x in self.ann:
            if any(k in ("ActivityType", "LocationSignature", "AdvertisedTrainIdent") and str(x.get(k)) != v
                   for k, v in eq.items()):
                continue
            adv = datetime.fromisoformat(x["AdvertisedTimeAtLocation"])
            if (lo and adv < lo) or (hi and adv > hi):
                continue
            out.append(x)
        out.sort(key=lambda x: x["AdvertisedTimeAtLocation"])
        return {"TrainAnnouncement": out}


class FakeTrafiklab:
    """Trafiklab Realtime APIs (stop lookup, departures, trips) for UL buses, from a list of bus trips."""
    AREAS = {"Storvreta": "740000751", "Uppsala Centralstation": "740000005", "Vattholma": "740000752"}

    def __init__(self):
        self.trips = []           # {"id", "line", "date", "stops": [(area name, "HH:MM")], "delay", "canceled"}
        self.urls = []
        self.fail = None          # HTTP code to answer with, e.g. 401

    def trip(self, ident, line, day, stops, delay=0, canceled=False):
        self.trips.append({"id": str(ident), "line": str(line), "date": day, "stops": stops, "delay": delay,
                           "canceled": canceled})

    @staticmethod
    def _iso(day, hm, add=0):
        return at(day, hm, add).strftime("%Y-%m-%dT%H:%M:%S")

    def get(self, url):
        import urllib.error, urllib.parse
        self.urls.append(url)
        if self.fail:
            raise urllib.error.HTTPError(url, self.fail, "Unauthorized", {}, None)
        path = urllib.parse.unquote(url.split("/v1/", 1)[1].split("?", 1)[0]).strip("/").split("/")
        if path[0] == "stops":
            name = path[2]
            groups = [{"id": a, "name": n, "area_type": "RIKSHALLPLATS", "average_daily_stop_times": 100.0,
                       "transport_modes": ["BUS", "TRAIN"], "stops": []}
                      for n, a in self.AREAS.items() if n.lower().startswith(name.lower())]
            return {"timestamp": "x", "query": {"query": name}, "stop_groups": groups}
        if path[0] == "departures":
            area, start = path[1], datetime.fromisoformat(path[2]).replace(tzinfo=TZ)
            deps = [{"scheduled": self._iso(start.date(), "07:10"), "realtime": self._iso(start.date(), "07:10"),
                     "delay": 0, "canceled": False, "route": {"designation": "41", "direction": "Uppsala C",
                                                              "transport_mode": "TRAIN"},
                     "trip": {"trip_id": "train", "start_date": str(start.date())}, "stop": {"id": "1", "name": "x"}}]
            for tr in self.trips:
                for i, (name, hm) in enumerate(tr["stops"][:-1]):
                    when = at(tr["date"], hm)
                    if self.AREAS[name] == area and start <= when < start + timedelta(minutes=60):
                        deps.append({"scheduled": self._iso(tr["date"], hm),
                                     "realtime": self._iso(tr["date"], hm, tr["delay"]),
                                     "delay": tr["delay"] * 60, "canceled": tr["canceled"],
                                     "route": {"designation": tr["line"], "direction": tr["stops"][-1][0],
                                               "transport_mode": "BUS", "name": "UL"},
                                     "trip": {"trip_id": tr["id"], "start_date": str(tr["date"])},
                                     "stop": {"id": "9", "name": name}, "scheduled_platform": {"designation": "B"},
                                     "realtime_platform": {"designation": "B"}, "is_realtime": True})
            return {"timestamp": "x", "departures": deps}
        if path[0] == "trips":
            tr = next((t for t in self.trips if t["id"] == path[1] and str(t["date"]) == path[2]), None)
            if not tr:
                raise urllib.error.HTTPError(url, 404, "Not found", {}, None)
            return {"route": {"designation": tr["line"]}, "calls": [
                {"scheduledDeparture": self._iso(tr["date"], hm), "realtimeDeparture": self._iso(tr["date"], hm, tr["delay"]),
                 "scheduledArrival": self._iso(tr["date"], hm), "realtimeArrival": self._iso(tr["date"], hm, tr["delay"]),
                 "departureCanceled": tr["canceled"], "arrivalCanceled": tr["canceled"],
                 "stop": {"id": "9", "area_id": self.AREAS[name], "name": name}} for name, hm in tr["stops"]]}
        raise AssertionError(url)


MODULES = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(ADDON, "*.py")))


class App:
    """All of the app's modules as one: reading finds a name in whichever module has it, and setting (patching) one
    replaces it in every module that uses it."""

    def __init__(self, mods):
        self.__dict__["_mods"] = mods

    def __getattr__(self, name):
        for m in self._mods:
            if hasattr(m, name):
                return getattr(m, name)
        raise AttributeError(name)

    def __setattr__(self, name, value):
        users = [m for m in self._mods if hasattr(m, name)]
        if not users:
            raise AttributeError(name)
        for m in users:
            setattr(m, name, value)

    def __delattr__(self, name):
        pass            # monkeypatch cleaning up: nothing to undo, the next make_app imports everything afresh


@pytest.fixture
def fake():
    return FakeTrafikverket()


@pytest.fixture
def make_app(tmp_path, monkeypatch, fake):
    """make_app(**options) -> the freshly imported app wired to the fake API and a temp data folder."""

    def _make(**options):
        opts = {"api_key": "test", "from_station": "Storvreta", "history_days": 0, **options}
        (tmp_path / "options.json").write_text(json.dumps(opts))
        monkeypatch.setenv("DATA_DIR", str(tmp_path))
        monkeypatch.setenv("WEB_DIR", os.path.join(ADDON, "web"))
        monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
        monkeypatch.syspath_prepend(ADDON)
        for m in MODULES:
            sys.modules.pop(m, None)            # the settings are read on import: start fresh
        mod = App([importlib.import_module(m) for m in MODULES])
        mod.__dict__["real_query"] = mod.query
        mod.query = fake.query
        mod.get_json = lambda url: fake.tl.get(url) if "trafiklab" in url else fake.smhi(url)
        return mod

    return _make

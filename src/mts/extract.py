"""Cut the large open datasets down to the study area.

Inputs:  MVV timetable (unzipped GTFS), Zensus 2022 population grid (100 m), city boundary from OpenStreetMap.
Outputs: small files in data/ that the analysis uses, so it can be repeated without the raw downloads.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from pyproj import Transformer
from shapely.geometry import LineString, Point
from shapely.ops import polygonize, unary_union
from shapely.prepared import prep

BOX = dict(lat=(47.95, 48.36), lon=(11.25, 11.85))  # Munich and its inner suburbs
FROM_MIN, TO_MIN = 6 * 60, 11 * 60  # part of the timetable that is kept: 06:00 to 11:00
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def in_box(lat, lon):
    return lat.between(*BOX["lat"]) & lon.between(*BOX["lon"])


def minutes(s: pd.Series) -> pd.Series:
    """HH:MM:SS to minutes after midnight (GTFS allows hours above 24)."""
    p = s.str.strip().str.split(":", expand=True).astype(float)
    return p[0] * 60 + p[1] + p[2] / 60


def services_on(gtfs: Path, date: str) -> set[str]:
    """Service ids that run on a date (YYYYMMDD), including exceptions."""
    on: set[str] = set()
    if (gtfs / "calendar.txt").exists():
        cal = pd.read_csv(gtfs / "calendar.txt", dtype=str)
        day = DAYS[pd.Timestamp(date).dayofweek]
        on = set(cal[(cal.start_date <= date) & (cal.end_date >= date) & (cal[day] == "1")].service_id)
    if (gtfs / "calendar_dates.txt").exists():
        ex = pd.read_csv(gtfs / "calendar_dates.txt", dtype=str)
        ex = ex[ex.date == date]
        on = (on | set(ex[ex.exception_type == "1"].service_id)) - set(ex[ex.exception_type == "2"].service_id)
    return on


def extract_gtfs(gtfs: Path, out: Path, date: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    stops = pd.read_csv(gtfs / "stops.txt", dtype=str)
    stops["stop_lat"], stops["stop_lon"] = stops.stop_lat.astype(float), stops.stop_lon.astype(float)
    # the feed lists every platform; keep the name of the station it belongs to
    parent = stops.stop_id.map(dict(zip(stops.stop_id, stops.get("parent_station", pd.Series(index=stops.index, dtype=str)))))
    stops["station"] = parent.map(dict(zip(stops.stop_id, stops.stop_name))).fillna(stops.stop_name)
    stops = stops[in_box(stops.stop_lat, stops.stop_lon)]
    keep = set(stops.stop_id)
    trips = pd.read_csv(gtfs / "trips.txt", dtype=str)
    trips = trips[trips.service_id.isin(services_on(gtfs, date))]
    ids = set(trips.trip_id)
    cols = ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"]
    parts = []
    for ch in pd.read_csv(gtfs / "stop_times.txt", dtype=str, usecols=cols, chunksize=1_000_000):
        parts.append(ch[ch.trip_id.isin(ids) & ch.stop_id.isin(keep)])
    st = pd.concat(parts)
    if st.empty:
        raise SystemExit(f"No service in the study area on {date}; is the date inside the feed's validity?")
    st["arr"] = minutes(st.arrival_time.fillna(st.departure_time)).round(2)
    st["dep"] = minutes(st.departure_time.fillna(st.arrival_time)).round(2)
    st["seq"] = st.stop_sequence.astype(int)
    st = st[(st.dep >= FROM_MIN) & (st.arr <= TO_MIN)].sort_values(["trip_id", "seq"])
    st = st[st.groupby("trip_id").trip_id.transform("size") > 1]
    trips = trips[trips.trip_id.isin(set(st.trip_id))]
    routes = pd.read_csv(gtfs / "routes.txt", dtype=str)
    routes = routes[routes.route_id.isin(set(trips.route_id))]
    num = {t: i for i, t in enumerate(trips.trip_id)}  # short trip numbers keep the files small
    trips.assign(trip=trips.trip_id.map(num))[["trip", "route_id"]].to_csv(out / "trips.csv.gz", index=False)
    st.assign(trip=st.trip_id.map(num))[["trip", "seq", "stop_id", "arr", "dep"]].to_csv(out / "stop_times.csv.gz", index=False)
    routes[["route_id", "route_short_name", "route_type"]].to_csv(out / "routes.csv", index=False)
    stops[stops.stop_id.isin(set(st.stop_id))][["stop_id", "stop_name", "station", "stop_lat", "stop_lon"]].to_csv(out / "stops.csv.gz", index=False)
    print(f"{date}: {len(trips)} trips, {len(st)} stop times, {st.stop_id.nunique()} stops, {len(routes)} routes")


def boundary_polygon(path: Path):
    """City polygon from an Overpass 'out geom' answer for one relation."""
    rel = json.loads(path.read_text())["elements"][0]
    lines = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]]) for m in rel["members"] if m["type"] == "way" and m["role"] == "outer"]
    return unary_union(list(polygonize(unary_union(lines))))


def extract_population(csv: Path, boundary: Path, out: Path) -> None:
    to_grid = Transformer.from_crs(4326, 3035, always_xy=True)
    to_geo = Transformer.from_crs(3035, 4326, always_xy=True)
    corners = [to_grid.transform(x, y) for x in BOX["lon"] for y in BOX["lat"]]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    head = pd.read_csv(csv, sep=";", nrows=5)
    xcol = next(c for c in head if c.lower().startswith("x_mp"))
    ycol = next(c for c in head if c.lower().startswith("y_mp"))
    pcol = next(c for c in head if "einwohner" in c.lower())
    parts = []
    for ch in pd.read_csv(csv, sep=";", usecols=[xcol, ycol, pcol], chunksize=1_000_000):
        parts.append(ch[ch[xcol].between(min(xs), max(xs)) & ch[ycol].between(min(ys), max(ys))])
    d = pd.concat(parts).rename(columns={xcol: "x", ycol: "y", pcol: "pop"})
    d["pop"] = pd.to_numeric(d["pop"], errors="coerce").fillna(0).astype(int)
    d["lon"], d["lat"] = to_geo.transform(d.x.to_numpy(), d.y.to_numpy())
    d = d[(d["pop"] > 0) & in_box(d.lat, d.lon)].copy()
    city = boundary_polygon(boundary)
    inside = prep(city)
    d["city"] = [int(inside.contains(Point(a, b))) for a, b in zip(d.lon, d.lat)]
    d["lon"], d["lat"] = d.lon.round(6), d.lat.round(6)
    d[["x", "y", "lon", "lat", "pop", "city"]].astype({"x": int, "y": int}).to_csv(out / "population.csv.gz", index=False)
    simple = city.simplify(0.0003)
    ring = simple if simple.geom_type == "Polygon" else max(simple.geoms, key=lambda g: g.area)
    (out / "city.json").write_text(json.dumps([[round(a, 5), round(b, 5)] for a, b in ring.exterior.coords]))
    print(f"{len(d)} populated cells with {d['pop'].sum()} residents; city: {d[d.city == 1]['pop'].sum()} residents")

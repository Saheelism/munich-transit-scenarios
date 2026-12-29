"""Timetable network: stops, connections and walking links."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

WALK_M_PER_MIN = 80.0  # 4.8 km/h
DETOUR = 1.3  # real walking distance / straight line
MAX_LINK_M = 500.0  # walking links between stops
TRANSFER_MIN = 2.0  # least time to change vehicles
MERGE_M = 300.0  # platforms with the same name within this distance are one stop

R_LAT = 111_195.0  # metres per degree of latitude


def to_xy(lat, lon):
    """Local flat coordinates in metres around Munich; error is below 0.5 % in the study area."""
    return np.column_stack([np.asarray(lon, float) * R_LAT * np.cos(np.radians(48.14)), np.asarray(lat, float) * R_LAT])


def mode_of(route_type: str) -> str:
    """U-Bahn, tram, rail or bus from basic and extended GTFS route types."""
    t = int(route_type)
    if t == 1 or 400 <= t < 500:
        return "U"
    if t == 0 or 900 <= t < 1000:
        return "T"
    if t == 2 or 100 <= t < 200:
        return "R"
    return "B"


def short_name(name: str) -> str:
    return re.sub(r"^München[,\s-]+", "", name.strip())


@dataclass
class Network:
    """stops: name, lat, lon. conn: dep, arr, a, b (stop numbers), trip, route (line name), mode. Sorted by dep."""

    stops: pd.DataFrame
    conn: pd.DataFrame
    notes: list[str] = field(default_factory=list)

    def copy(self) -> "Network":
        return Network(self.stops.copy(), self.conn.copy(), list(self.notes))

    def find(self, name: str, near: tuple[float, float] | None = None, line: str | None = None) -> int:
        """Stop number for a name. `line` limits the search to stops that line serves; `near` (lat, lon) picks the closest."""
        want = short_name(name).lower()
        pool = self.stops
        if line:
            c = self.conn[self.conn.route == line]
            pool = pool.loc[sorted(set(c.a) | set(c.b))]
        names = pool.name.str.lower()
        hit = pool[names == want]
        if hit.empty:
            hit = pool[names.str.startswith(want)]
        if hit.empty:
            raise KeyError(f"No stop called '{name}'" + (f" on line {line}" if line else ""))
        if near is not None and len(hit) > 1:
            d = np.linalg.norm(to_xy(hit.lat, hit.lon) - to_xy([near[0]], [near[1]]), axis=1)
            return int(hit.index[int(d.argmin())])
        return int(hit.index[0])

    def add_stop(self, name: str, lat: float, lon: float) -> int:
        i = len(self.stops)
        self.stops.loc[i] = [name, lat, lon]
        return i

    def links(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Walking links between nearby stops as (pointer, target, minutes)."""
        xy = to_xy(self.stops.lat, self.stops.lon)
        near = cKDTree(xy).query_ball_point(xy, MAX_LINK_M)
        ptr = np.zeros(len(xy) + 1, np.int64)
        to, mins = [], []
        for i, js in enumerate(near):
            js = [j for j in js if j != i]
            ptr[i + 1] = ptr[i] + len(js)
            to.extend(js)
            mins.extend(np.maximum(1.0, np.linalg.norm(xy[js] - xy[i], axis=1) * DETOUR / WALK_M_PER_MIN) if js else [])
        return ptr, np.array(to, np.int32), np.array(mins, np.float64)


def merge_platforms(stops: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """One stop per place: rows with the same name within MERGE_M belong together."""
    stops = stops.assign(name=stops.stop_name.map(short_name))
    xy = to_xy(stops.stop_lat, stops.stop_lon)
    ids = stops.stop_id.to_numpy()
    number: dict[str, int] = {}
    rows = []
    for name, idx in stops.groupby("name", sort=True).indices.items():
        left = list(idx)
        while left:
            seed = left[0]
            group = [i for i in left if np.hypot(*(xy[i] - xy[seed])) <= MERGE_M]
            left = [i for i in left if i not in group]
            for i in group:
                number[ids[i]] = len(rows)
            rows.append((name, stops.stop_lat.to_numpy()[group].mean(), stops.stop_lon.to_numpy()[group].mean()))
    return pd.DataFrame(rows, columns=["name", "lat", "lon"]), number


def load(data: Path) -> Network:
    stops, number = merge_platforms(pd.read_csv(data / "stops.csv.gz", dtype={"stop_id": str}))
    routes = pd.read_csv(data / "routes.csv", dtype=str)
    routes["route_short_name"] = routes.route_short_name.fillna("?").str.strip()
    trips = pd.read_csv(data / "trips.csv.gz", dtype={"route_id": str}).merge(routes, on="route_id")
    st = pd.read_csv(data / "stop_times.csv.gz", dtype={"stop_id": str}).sort_values(["trip", "seq"])
    st["stop"] = st.stop_id.map(number)
    nxt = st.shift(-1)
    ok = (nxt.trip == st.trip) & (nxt.stop != st.stop) & (nxt.arr >= st.dep)
    c = pd.DataFrame({"dep": st.dep, "arr": nxt.arr, "a": st.stop, "b": nxt.stop, "trip": st.trip})[ok]
    c = c.merge(trips.assign(mode=trips.route_type.map(mode_of), route=trips.route_short_name)[["trip", "route", "mode"]], on="trip")
    c = c.astype({"a": np.int32, "b": np.int32, "trip": np.int32}).sort_values(["dep", "arr"], kind="stable").reset_index(drop=True)
    return Network(stops, c)

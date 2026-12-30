"""How many residents can be reached from every populated area within a time budget.

Method: a connection scan (Dibbelt et al. 2013) from each origin for several departure times, door to door:
walk to a stop, wait, ride, change, walk to the destination. The result is the average over the departure times,
so waiting is included.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from numba import njit, prange
from scipy.spatial import cKDTree

from .network import DETOUR, TRANSFER_MIN, WALK_M_PER_MIN, Network, to_xy

MAX_WALK_M = 800.0  # straight line, from the door to a stop and from a stop to the door


def zones(pop: pd.DataFrame, size: int = 200) -> pd.DataFrame:
    """Group the 100 m census cells into larger squares, placed at the centre of their residents."""
    g = pop.assign(zx=pop.x // size, zy=pop.y // size, wlat=pop.lat * pop["pop"], wlon=pop.lon * pop["pop"], cp=pop.city * pop["pop"])
    z = g.groupby(["zx", "zy"], as_index=False).agg(pop=("pop", "sum"), wlat=("wlat", "sum"), wlon=("wlon", "sum"), cp=("cp", "sum"))
    z["lat"], z["lon"] = z.wlat / z["pop"], z.wlon / z["pop"]
    z["city"] = (z.cp * 2 > z["pop"]).astype(int)
    z["x"], z["y"] = z.zx * size + size // 2, z.zy * size + size // 2
    return z[["x", "y", "lat", "lon", "pop", "city"]]


def _near(a: np.ndarray, b: np.ndarray):
    """For each point in a: points of b within walking distance, as (pointer, index, minutes)."""
    hits = cKDTree(b).query_ball_point(a, MAX_WALK_M)
    ptr = np.zeros(len(a) + 1, np.int64)
    ptr[1:] = np.cumsum([len(h) for h in hits])
    idx = np.fromiter((j for h in hits for j in h), np.int32, ptr[-1])
    src = np.repeat(np.arange(len(a)), np.diff(ptr))
    mins = np.linalg.norm(a[src] - b[idx], axis=1) * DETOUR / WALK_M_PER_MIN
    return ptr, idx, mins


@njit(parallel=True, cache=True)
def _scan(dep, arr, ca, cb, trip, n_trips, n_stops, l_ptr, l_to, l_min, o_ptr, o_stop, o_min,
          d_ptr, d_zone, d_min, w_ptr, w_zone, w_min, pop, starts, budgets, transfer):
    n = len(o_ptr) - 1
    nz, nt, nb = len(pop), len(starts), len(budgets)
    limit = budgets.max()
    out = np.zeros((n, nb))
    for o in prange(n):
        ready = np.empty(n_stops)  # when a vehicle can be boarded
        reach = np.empty(n_stops)  # when the traveller stands at the stop
        rode = np.empty(n_stops)  # earliest arrival by vehicle; walks may only follow a ride, never another walk
        aboard = np.zeros(n_trips, np.uint8)
        best = np.empty(nz)
        for s in range(nt):
            t0 = starts[s]
            ready[:] = np.inf; reach[:] = np.inf; rode[:] = np.inf; aboard[:] = 0; best[:] = np.inf
            for i in range(o_ptr[o], o_ptr[o + 1]):
                t = t0 + o_min[i]
                if t < reach[o_stop[i]]:
                    reach[o_stop[i]] = t; ready[o_stop[i]] = t
            for k in range(np.searchsorted(dep, t0), len(dep)):
                if dep[k] > t0 + limit:
                    break
                tr = trip[k]
                if not aboard[tr]:
                    if ready[ca[k]] > dep[k]:
                        continue
                    aboard[tr] = 1
                b, a = cb[k], arr[k]
                if a < rode[b]:
                    rode[b] = a
                    if a < reach[b]:
                        reach[b] = a
                    if a + transfer < ready[b]:
                        ready[b] = a + transfer
                    for j in range(l_ptr[b], l_ptr[b + 1]):
                        w = a + l_min[j]
                        q = l_to[j]
                        if w < reach[q]:
                            reach[q] = w
                        w = a + max(l_min[j], transfer)
                        if w < ready[q]:
                            ready[q] = w
            for i in range(w_ptr[o], w_ptr[o + 1]):  # places close enough to walk all the way
                best[w_zone[i]] = w_min[i]
            for q in range(n_stops):
                r = reach[q] - t0
                if r > limit:
                    continue
                for i in range(d_ptr[q], d_ptr[q + 1]):
                    v = r + d_min[i]
                    if v < best[d_zone[i]]:
                        best[d_zone[i]] = v
            for z in range(nz):
                for m in range(nb):
                    if best[z] <= budgets[m]:
                        out[o, m] += pop[z] / nt
    return out


@njit(parallel=True, cache=True)
def _times(dep, arr, ca, cb, trip, n_trips, n_stops, l_ptr, l_to, l_min, o_ptr, o_stop, o_min,
          d_ptr, d_zone, d_min, w_ptr, w_zone, w_min, nz, starts, limit, transfer):
    n = len(o_ptr) - 1
    nt = len(starts)
    out = np.zeros((n, nz), np.float32)
    for o in prange(n):
        ready = np.empty(n_stops)  # when a vehicle can be boarded
        reach = np.empty(n_stops)  # when the traveller stands at the stop
        rode = np.empty(n_stops)  # earliest arrival by vehicle; walks may only follow a ride, never another walk
        aboard = np.zeros(n_trips, np.uint8)
        best = np.empty(nz)
        for s in range(nt):
            t0 = starts[s]
            ready[:] = np.inf; reach[:] = np.inf; rode[:] = np.inf; aboard[:] = 0; best[:] = np.inf
            for i in range(o_ptr[o], o_ptr[o + 1]):
                t = t0 + o_min[i]
                if t < reach[o_stop[i]]:
                    reach[o_stop[i]] = t; ready[o_stop[i]] = t
            for k in range(np.searchsorted(dep, t0), len(dep)):
                if dep[k] > t0 + limit:
                    break
                tr = trip[k]
                if not aboard[tr]:
                    if ready[ca[k]] > dep[k]:
                        continue
                    aboard[tr] = 1
                b, a = cb[k], arr[k]
                if a < rode[b]:
                    rode[b] = a
                    if a < reach[b]:
                        reach[b] = a
                    if a + transfer < ready[b]:
                        ready[b] = a + transfer
                    for j in range(l_ptr[b], l_ptr[b + 1]):
                        w = a + l_min[j]
                        q = l_to[j]
                        if w < reach[q]:
                            reach[q] = w
                        w = a + max(l_min[j], transfer)
                        if w < ready[q]:
                            ready[q] = w
            for i in range(w_ptr[o], w_ptr[o + 1]):  # places close enough to walk all the way
                best[w_zone[i]] = w_min[i]
            for q in range(n_stops):
                r = reach[q] - t0
                if r > limit:
                    continue
                for i in range(d_ptr[q], d_ptr[q + 1]):
                    v = r + d_min[i]
                    if v < best[d_zone[i]]:
                        best[d_zone[i]] = v
            for z in range(nz):
                out[o, z] += min(best[z], limit) / nt
    return out


@dataclass
class Window:
    start: float = 450.0  # 07:30
    end: float = 510.0  # 08:30
    step: float = 5.0


def reachable(net: Network, z: pd.DataFrame, budgets=(30.0, 45.0, 60.0), window: Window = Window(), origins=None):
    """Residents reachable from each zone (or only from the zones `origins`) per time budget."""
    sxy, zxy = to_xy(net.stops.lat, net.stops.lon), to_xy(z.lat, z.lon)
    start = zxy if origins is None else zxy[origins]
    c = net.conn
    c = c[(c.dep >= window.start) & (c.dep <= window.end + max(budgets))]
    trip, uniq = pd.factorize(c.trip)
    return _scan(
        c.dep.to_numpy(np.float64), c.arr.to_numpy(np.float64), c.a.to_numpy(np.int32), c.b.to_numpy(np.int32),
        trip.astype(np.int32), len(uniq), len(sxy), *net.links(), *_near(start, sxy), *_near(sxy, zxy), *_near(start, zxy),
        z["pop"].to_numpy(np.float64), np.arange(window.start, window.end, window.step), np.array(budgets, np.float64), TRANSFER_MIN)


LONGEST = 120.0  # minutes; places further away count as this far


def travel_times(net: Network, z: pd.DataFrame, origins: np.ndarray, window: Window = Window()) -> np.ndarray:
    """Average door-to-door minutes from the zones `origins` to every zone."""
    sxy, zxy = to_xy(net.stops.lat, net.stops.lon), to_xy(z.lat, z.lon)
    c = net.conn
    c = c[(c.dep >= window.start) & (c.dep <= window.end + LONGEST)]
    trip, uniq = pd.factorize(c.trip)
    return _times(
        c.dep.to_numpy(np.float64), c.arr.to_numpy(np.float64), c.a.to_numpy(np.int32), c.b.to_numpy(np.int32),
        trip.astype(np.int32), len(uniq), len(sxy), *net.links(), *_near(zxy[origins], sxy), *_near(sxy, zxy), *_near(zxy[origins], zxy),
        len(z), np.arange(window.start, window.end, window.step), LONGEST, TRANSFER_MIN)


def minutes_saved(pairs: list[tuple[Network, Network]], z: pd.DataFrame, spread: list[float], window: Window = Window(), chunk: int = 400) -> dict:
    """Minutes saved per public transport trip, for each zone and each (before, after) pair of networks.

    Nobody publishes who travels where, so trips are spread over all residents of the study area: a place that takes t minutes
    attracts trips in proportion to its residents times exp(-t / s). The values s in `spread` say how willing people are to travel far.
    Trips are fixed as in the first network (nobody changes destination), and walking all the way is not counted as a trip.
    """
    pop, zxy = z["pop"].to_numpy(float), to_xy(z.lat, z.lon)
    n = len(z)
    saved = np.zeros((len(pairs), len(spread), n)); mean_time = np.zeros((len(spread), n))
    for i in range(0, n, chunk):
        o = np.arange(i, min(n, i + chunk))
        walk = np.linalg.norm(zxy[o][:, None] - zxy[None], axis=2) * DETOUR / WALK_M_PER_MIN
        cache = {}

        def time(net):
            if id(net) not in cache:
                cache[id(net)] = travel_times(net, z, o, window)
            return cache[id(net)]

        base = time(pairs[0][0])
        ride = (base < walk - 1) & (base < LONGEST - 1)
        for j, s in enumerate(spread):
            w = pop * np.exp(-base / s) * ride
            w /= np.maximum(w.sum(1, keepdims=True), 1e-12)
            mean_time[j, o] = (w * base).sum(1)
            for k, (a, b) in enumerate(pairs):
                saved[k, j, o] = (w * (time(a) - time(b))).sum(1)
    return {"saved": saved, "mean_time": mean_time}

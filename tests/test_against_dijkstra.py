"""The connection scan must agree with a separately written, slower method (Dijkstra on departures) on the real timetable."""
import heapq
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from mts import access, scenarios
from mts.network import DETOUR, TRANSFER_MIN, WALK_M_PER_MIN, load, to_xy

DATA = Path(__file__).parents[1] / "data"
CONFIG = Path(__file__).parents[1] / "config/scenarios.yaml"


def dijkstra(net, origin, zone_xy, pop, t0, budget):
    """Residents reachable from one point. States are 'standing at a stop' and 'sitting in a trip at a hop'."""
    sxy = to_xy(net.stops.lat, net.stops.lon)
    rides = defaultdict(list)
    for r in net.conn[(net.conn.dep >= t0) & (net.conn.dep <= t0 + budget)].itertuples():
        rides[r.trip].append((r.dep, r.arr, r.a, r.b))
    board = defaultdict(list)
    for trip, hops in rides.items():
        hops.sort()
        for k, h in enumerate(hops):
            board[h[2]].append((h[0], trip, k))
    ptr, to, mins = net.links()
    reach, ready, heap = {}, {}, []
    d = np.linalg.norm(sxy - origin, axis=1)
    for s in np.flatnonzero(d <= access.MAX_WALK_M):
        t = t0 + d[s] * DETOUR / WALK_M_PER_MIN
        reach[s] = t
        heapq.heappush(heap, (t, int(s)))
    first = {}  # earliest hop already used per trip
    while heap:
        t, s = heapq.heappop(heap)
        if ready.get(s, np.inf) <= t or t > t0 + budget:
            continue
        ready[s] = t
        for dep, trip, k in board[s]:
            if dep < t or first.get(trip, 10**9) <= k:
                continue
            hops = rides[trip]
            for j in range(k, min(first.get(trip, 10**9), len(hops))):
                _, arr, _, b = hops[j]
                reach[b] = min(reach.get(b, np.inf), arr)
                heapq.heappush(heap, (arr + TRANSFER_MIN, b))
                for q, w in zip(to[ptr[b]:ptr[b + 1]], mins[ptr[b]:ptr[b + 1]]):
                    reach[q] = min(reach.get(q, np.inf), arr + w)
                    heapq.heappush(heap, (arr + max(w, TRANSFER_MIN), int(q)))
            first[trip] = k
    best = np.full(len(zone_xy), np.inf)
    d = np.linalg.norm(zone_xy - origin, axis=1)
    near = d <= access.MAX_WALK_M
    best[near] = d[near] * DETOUR / WALK_M_PER_MIN
    for s, t in reach.items():
        d = np.linalg.norm(zone_xy - sxy[s], axis=1)
        near = d <= access.MAX_WALK_M
        best[near] = np.minimum(best[near], t - t0 + d[near] * DETOUR / WALK_M_PER_MIN)
    return pop[best <= budget].sum()


@pytest.mark.skipif(not (DATA / "stops.csv.gz").exists(), reason="needs the extracted data")
@pytest.mark.parametrize("name", ["today", "closed_u5"])
def test_same_result_on_the_real_network(name):
    steps = yaml.safe_load(CONFIG.read_text())["scenarios"][name]["steps"]
    net = scenarios.apply(load(DATA), steps)
    z = access.zones(pd.read_csv(DATA / "population.csv.gz"))
    pick = np.random.default_rng(1).choice(np.flatnonzero(z.city == 1), 12, replace=False)
    xy, pop = to_xy(z.lat, z.lon), z["pop"].to_numpy()
    fast = access.reachable(net, z, (45.0,), access.Window(455, 456, 5), origins=pick)[:, 0]
    slow = [dijkstra(net, xy[i], xy, pop, 455.0, 45.0) for i in pick]
    assert fast == pytest.approx(slow)

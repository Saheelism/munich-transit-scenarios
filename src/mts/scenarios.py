"""Changes to the network. Each scenario in config/scenarios.yaml is a list of these steps."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from .network import Network


def _sorted(net: Network, conn: pd.DataFrame) -> Network:
    net.conn = conn.astype({"a": np.int32, "b": np.int32, "trip": np.int32}).sort_values(["dep", "arr"], kind="stable").reset_index(drop=True)
    return net


def _place(net: Network, s: dict, near=None) -> int:
    """A station from the config: an existing stop (`stop`) or a new one (`name`, `lat`, `lon`)."""
    if "stop" in s:
        return net.find(s["stop"], near=near)
    return net.add_stop(s["name"], s["lat"], s["lon"])


def extend_line(net: Network, line: str, terminus: str, stations: list[dict], dwell: float = 0.5) -> Network:
    """Run every trip that starts or ends at `terminus` on to new stations. `minutes` is the time from the stop before."""
    t = net.find(terminus, line=line)
    new = [_place(net, s) for s in stations]
    run = [float(s["minutes"]) for s in stations]
    chain = [t, *new]
    c = net.conn
    mine = c[c.route == line]
    first, last = mine.groupby("trip").head(1), mine.groupby("trip").tail(1)
    rows = []
    for r in last[last.b == t].itertuples():  # outbound: keep going after the old last stop
        now = r.arr + dwell
        for k, m in enumerate(run):
            rows.append((now, now + m, chain[k], chain[k + 1], r.trip, line, r.mode))
            now += m + dwell
    n_out = len(rows)
    for r in first[first.a == t].itertuples():  # inbound: start earlier, reach the old first stop on time
        now = r.dep - dwell
        for k, m in enumerate(run):
            rows.append((now - m, now, chain[k + 1], chain[k], r.trip, line, r.mode))
            now -= m + dwell
    if not n_out or n_out == len(rows):
        raise ValueError(f"No {line} trips in both directions at {terminus}")
    net.notes.append(f"{line}: {n_out // len(run)} trips extended outbound, {(len(rows) - n_out) // len(run)} inbound")
    return _sorted(net, pd.concat([c, pd.DataFrame(rows, columns=c.columns)]))


def close_section(net: Network, lines: str, stations: list[str]) -> Network:
    """Stop the matching lines between the listed stations. Trips are cut in two, so nobody can stay on board through the gap."""
    c = net.conn
    hit = c.route.map(lambda r: re.fullmatch(lines, r) is not None).to_numpy()
    served = c[hit]
    pool = set(served.a) | set(served.b)
    closed = {i for i in pool if net.stops.name[i] in stations}
    missing = set(stations) - {net.stops.name[i] for i in closed}
    if missing:
        raise KeyError(f"Stations not served by {lines}: {sorted(missing)}")
    gone = hit & c.a.isin(closed).to_numpy() & c.b.isin(closed).to_numpy()
    # number of removed hops before each row of the same trip = which piece of the trip it belongs to
    piece = pd.Series(gone.astype(int)).groupby(c.trip.to_numpy()).cumsum().to_numpy()
    out = c[~gone].copy()
    piece = piece[~gone]
    cut = piece > 0
    keys = pd.factorize(pd.MultiIndex.from_arrays([out.trip[cut], piece[cut]]))[0]
    trip = out.trip.to_numpy().copy()
    trip[cut] = c.trip.max() + 1 + keys
    out["trip"] = trip
    net.notes.append(f"{gone.sum()} hops closed on {', '.join(sorted(set(c.route[gone])))}")
    return _sorted(net, out)


def add_line(net: Network, line: str, mode: str, stations: list[dict], headway: float, first: float = 360, last: float = 660, dwell: float = 0.5) -> Network:
    """A new line in both directions with a fixed headway (minutes). The first station has `minutes: 0`."""
    ids = [_place(net, s) for s in stations]
    run = [float(s["minutes"]) for s in stations[1:]]
    trip = int(net.conn.trip.max()) + 1
    rows = []
    for order, times in ((ids, run), (ids[::-1], run[::-1])):
        for start in np.arange(first, last, headway):
            now = start
            for k, m in enumerate(times):
                rows.append((now, now + m, order[k], order[k + 1], trip, line, mode))
                now += m + dwell
            trip += 1
    net.notes.append(f"{line}: new line every {headway} min")
    return _sorted(net, pd.concat([net.conn, pd.DataFrame(rows, columns=net.conn.columns)]))


STEPS = {"extend_line": extend_line, "close_section": close_section, "add_line": add_line}


def apply(base: Network, steps: list[dict]) -> Network:
    net = base.copy()
    for step in steps:
        args = dict(step)
        net = STEPS[args.pop("type")](net, **args)
    return net

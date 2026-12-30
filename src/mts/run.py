"""Compute every scenario and write the results, the figures and the data for the web page."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from . import access, scenarios
from .network import Network, load, to_xy

NEAR_M = 800  # "close to a new station"


def mean(v, w):
    return float(np.average(v, weights=w))


def compare(before, after, pop) -> dict:
    """Summary of a change in reachable residents, weighted by the people who live in each zone."""
    d, pct = after - before, (after - before) / np.maximum(before, 1) * 100
    share = {f"residents_{sign}_{q}pct": int(pop[(k * pct >= q)].sum()) for sign, k in (("gain", 1), ("lose", -1)) for q in (1, 5, 10, 20)}
    return {"mean_before": round(mean(before, pop)), "mean_after": round(mean(after, pop)), "mean_change": round(mean(d, pop)),
            "mean_change_pct": round(100 * mean(d, pop) / mean(before, pop), 2), **share}


def summarise(z: pd.DataFrame, res: dict, cfg: dict) -> dict:
    city = (z.city == 1).to_numpy()
    pop = z["pop"].to_numpy(float)[city]
    main = cfg["budgets"].index(cfg["main_budget"])
    out = {"city_residents": int(pop.sum()), "main_budget": cfg["main_budget"], "budgets": {}}
    for i, b in enumerate(cfg["budgets"]):
        a = {k: v[city, i] for k, v in res.items()}
        effect = {"u5_normal_day": compare(a["today"], a["u5"], pop), "closure_without_u5": compare(a["today"], a["closed"], pop),
                  "closure_with_u5": compare(a["today"], a["closed_u5"], pop), "u5_during_closure": compare(a["closed"], a["closed_u5"], pop)}
        loss = -effect["closure_without_u5"]["mean_change"]
        effect["share_of_closure_loss_avoided_pct"] = round(100 * effect["u5_during_closure"]["mean_change"] / loss, 1)
        effect["sensitivity"] = {}
        for k, sc in cfg["sensitivity"].items():
            during = compare(a["closed"], a[f"{k}_closed"], pop)
            effect["sensitivity"][k] = {"title": sc["title"], "normal_day": compare(a["today"], a[k], pop), "during_closure": during,
                                        "share_of_closure_loss_avoided_pct": round(100 * during["mean_change"] / loss, 1)}
        out["budgets"][str(b)] = effect

    a = {k: v[city, main] for k, v in res.items()}
    new = cfg["u5"]["stations"]
    xy = to_xy(z.lat, z.lon)[city]
    d = np.min([np.linalg.norm(xy - to_xy([s["lat"]], [s["lon"]]), axis=1) for s in new], axis=0)
    m = d <= NEAR_M
    out["near_new_stations"] = {"radius_m": NEAR_M, "residents": int(pop[m].sum()), "u5_normal_day": compare(a["today"][m], a["u5"][m], pop[m]),
                                "closure_without_u5": compare(a["today"][m], a["closed"][m], pop[m]), "u5_during_closure": compare(a["closed"][m], a["closed_u5"][m], pop[m])}

    # who benefits: city residents in five equal groups by how much they can reach today
    order = np.argsort(a["today"], kind="stable")
    group = np.minimum((np.cumsum(pop[order]) - pop[order] / 2) / pop.sum() * 5, 4.999).astype(int)
    out["fifths_by_access_today"] = []
    for g in range(5):
        i = order[group == g]
        w = pop[i]
        out["fifths_by_access_today"].append({"group": g + 1, "today": round(mean(a["today"][i], w)), "u5_normal_day": round(mean((a["u5"] - a["today"])[i], w)),
                                              "closure": round(mean((a["closed"] - a["today"])[i], w)), "u5_during_closure": round(mean((a["closed_u5"] - a["closed"])[i], w))})
    return out


def time_summary(z: pd.DataFrame, r: dict, cfg: dict) -> dict:
    """Hours saved per working day and their value. Pairs in r: U5 on a normal day, U5 during the closure."""
    c = cfg["time_savings"]
    pop, city = z["pop"].to_numpy(float), (z.city == 1).to_numpy()
    d = np.min([np.linalg.norm(to_xy(z.lat, z.lon) - to_xy([s["lat"]], [s["lon"]]), axis=1) for s in cfg["u5"]["stations"]], axis=0)
    m = city & (d <= NEAR_M)
    hours = lambda k, j: float((pop * r["saved"][k, j]).sum() * c["trips_per_day"] / 60)
    million = lambda h: round(h * c["days_per_year"] * c["eur_per_hour"] / 1e6, 2)
    versions = [{"spread": s, "main": s == c["main_spread"], "trip_minutes": round(mean(r["mean_time"][j], pop), 1), "hours_normal": round(hours(0, j)),
                 "hours_closure": round(hours(1, j)), "million_year": million(hours(0, j))} for j, s in enumerate(c["spreads"])]
    j = c["spreads"].index(c["main_spread"])
    v = versions[j]
    return {"trips": c["trips_per_day"], "eur_per_hour": c["eur_per_hour"], "days": c["days_per_year"], "city_seconds": round(60 * mean(r["saved"][0, j][city], pop[city])),
            "near_minutes": round(mean(r["saved"][0, j][m], pop[m]), 2), "near_share_of_hours": round(float((pop * r["saved"][0, j])[m].sum() / (pop * r["saved"][0, j]).sum()), 3),
            "hours_day": v["hours_normal"], "closure_ratio": round(v["hours_closure"] / v["hours_normal"], 2), "million_year": v["million_year"], "versions": versions}


def line_shapes(net: Network) -> dict[str, list]:
    """U-Bahn, S-Bahn and tram lines as station pairs, for drawing."""
    c = net.conn
    sbahn = c.route.str.fullmatch(r"S\d+")
    keep = c.assign(mode=c["mode"].mask(sbahn, "S"))[c["mode"].isin(["U", "T"]) | sbahn]
    seen, out = set(), {"U": [], "S": [], "T": []}
    st, lat, lon = net.stops.station.to_numpy(), net.stops.lat.to_numpy(), net.stops.lon.to_numpy()
    centre = net.stops.groupby("station")[["lat", "lon"]].mean()
    for a, b, kind in keep[["a", "b", "mode"]].drop_duplicates().itertuples(index=False):
        key = (kind, *sorted((st[a], st[b])))
        if key in seen or st[a] == st[b]:
            continue
        seen.add(key)
        if kind == "T":
            out[kind].append([lat[a], lon[a], lat[b], lon[b]])
        else:  # platforms of one station share a point so that lines meet
            pa, pb = (centre.loc[s] if centre.loc[s].sub([lat[i], lon[i]]).abs().max() < 0.004 else pd.Series({"lat": lat[i], "lon": lon[i]}) for s, i in ((st[a], a), (st[b], b)))
            out[kind].append([pa.lat, pa.lon, pb.lat, pb.lon])
    return {k: [[round(float(x), 5) for x in s] for s in v] for k, v in out.items()}


def grid_fit(cells: pd.DataFrame) -> list[list[float]]:
    """Quadratic fit from (lon, lat) to census grid metres, so that the page can draw without a projection library."""
    u, v = cells.lon - 11.55, cells.lat - 48.14
    m = np.column_stack([np.ones(len(u)), u, v, u * u, u * v, v * v])
    return [np.linalg.lstsq(m, cells[c], rcond=None)[0].round(3).tolist() for c in ("x", "y")]


def run(config: Path, data: Path, out: Path) -> None:
    cfg = yaml.safe_load(config.read_text())
    base = load(data)
    cells = pd.read_csv(data / "population.csv.gz")
    z = access.zones(cells)
    print(f"{len(base.stops)} platforms and stops, {len(base.conn)} connections, {len(z)} zones with {z['pop'].sum()} residents")
    res = {}
    runs = dict(cfg["scenarios"])
    for name, sc in cfg["sensitivity"].items():  # each variant on a normal day and during the closure
        runs[name] = sc
        runs[f"{name}_closed"] = {"steps": [cfg["closure"], *sc["steps"]]}
    for name, sc in runs.items():
        net = scenarios.apply(base, sc["steps"])
        res[name] = access.reachable(net, z, cfg["budgets"], access.Window(**cfg["window"]))
        print(f"{name}: {'; '.join(net.notes) or 'timetable as published'}")
    out.mkdir(parents=True, exist_ok=True)
    summary = summarise(z, res, cfg)
    n = {k: scenarios.apply(base, sc["steps"]) for k, sc in cfg["scenarios"].items()}
    times = access.minutes_saved([(n["today"], n["u5"]), (n["closed"], n["closed_u5"])], z, cfg["time_savings"]["spreads"], access.Window(**cfg["window"]))
    summary["minutes"] = time_summary(z, times, cfg)
    print("time savings:", json.dumps(summary["minutes"], indent=1))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    table = z.copy()
    for name, v in res.items():
        for i, b in enumerate(cfg["budgets"]):
            table[f"{name}_{b}"] = v[:, i].round().astype(int)
    main = cfg["time_savings"]["spreads"].index(cfg["time_savings"]["main_spread"])
    table["minutes_saved"], table["minutes_saved_closed"] = times["saved"][0, main].round(2), times["saved"][1, main].round(2)
    table.round({"lat": 5, "lon": 5}).to_csv(out / "zones.csv.gz", index=False)

    web = {"summary": summary, "city": [[b, a] for a, b in json.loads((data / "city.json").read_text())], "lines": line_shapes(base),
           "stations": [[s["name"].replace(" (U)", ""), s["lat"], s["lon"]] for s in cfg["u5"]["stations"]], "terminus": [48.13547, 11.50192],
           "budgets": cfg["budgets"], "fit": grid_fit(cells), "source": (data / "SOURCE.txt").read_text().splitlines(),
           "zones": {"x": (z.x // 200).tolist(), "y": (z.y // 200).tolist(), "pop": z["pop"].tolist(), "city": z.city.tolist(),
                     "minutes": [(times["saved"][k, main] * 10).round().astype(int).tolist() for k in (0, 1)],
                     "reach": {k: [(res[k][:, i] / 100).round().astype(int).tolist() for i in range(len(cfg["budgets"]))] for k in cfg["scenarios"]}}}
    (out / "web.json").write_text(json.dumps(web, separators=(",", ":"), ensure_ascii=False))
    from .figures import draw
    draw(web, summary, out)
    print(json.dumps(summary["budgets"][str(cfg["main_budget"])], indent=1))

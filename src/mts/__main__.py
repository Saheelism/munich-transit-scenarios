"""Command line: `python -m mts extract ...` prepares the data, `python -m mts run` computes the scenarios."""
import argparse
from pathlib import Path


def main():
    p = argparse.ArgumentParser(prog="mts", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract", help="cut the raw downloads to the study area")
    e.add_argument("--gtfs", type=Path, required=True, help="folder with the unzipped MVV GTFS feed")
    e.add_argument("--census", type=Path, required=True, help="Zensus 2022 population, 100 m grid (csv)")
    e.add_argument("--boundary", type=Path, required=True, help="city boundary, Overpass json")
    e.add_argument("--date", required=True, help="YYYYMMDD")
    e.add_argument("--out", type=Path, default=Path("data"))
    r = sub.add_parser("run", help="compute all scenarios in config/scenarios.yaml")
    r.add_argument("--config", type=Path, default=Path("config/scenarios.yaml"))
    r.add_argument("--data", type=Path, default=Path("data"))
    r.add_argument("--out", type=Path, default=Path("results"))
    a = p.parse_args()
    if a.cmd == "extract":
        from .extract import extract_gtfs, extract_population
        extract_gtfs(a.gtfs, a.out, a.date)
        extract_population(a.census, a.boundary, a.out)
    else:
        from .run import run
        run(a.config, a.data, a.out)


if __name__ == "__main__":
    main()

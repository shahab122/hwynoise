"""Command line: hwynoise run | run-all | export-dashboard | imagery-check | counties"""
from __future__ import annotations

import argparse
from pathlib import Path


def main(argv=None):
    p = argparse.ArgumentParser(prog="hwynoise", description="Screen highway noise hotspots and candidate walls.")
    sub = p.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--state", default="FL")
    common.add_argument("--root", default="hwynoise_data", help="folder for downloads and results")
    common.add_argument("--area", default="county", choices=["county", "test"])
    common.add_argument("--validation", default="builtin", help='CSV of TNM receptors to validate against (default: the set shipped with the package; "none" to skip)')
    common.add_argument("--saved-only", action="store_true", help="use only parcel tiles already downloaded")
    common.add_argument("--mh-units-per-acre", type=float, help="mobile home park density (default 8)")
    common.add_argument("--road-access", choices=["all", "limited"], default="all",
                        help='"all": every road at 55 mph and 30,000 vehicles a day or more (default, as in the paper); '
                             '"limited": leave out roads FDOT records as having no access control (e.g. US 98)')

    r = sub.add_parser("run", parents=[common], help="screen one county")
    r.add_argument("county")
    r.add_argument("--synthetic", action="store_true", help="made-up data, no downloads (test the installation)")

    ra = sub.add_parser("run-all", parents=[common], help="screen several counties, or all of them")
    ra.add_argument("counties", nargs="+", help='county names, or "all"')
    ra.add_argument("--mh-sensitivity", type=float, nargs="*", default=[], help="extra mobile home densities, e.g. 5 12")

    e = sub.add_parser("export-dashboard", help="write dashboard data from county results")
    e.add_argument("results", help="folder with <county>_county result folders")
    e.add_argument("dashboard", help="dashboard folder (data/ is written inside)")

    i = sub.add_parser("imagery-check", help="write imagery_check.csv for all counties run")
    i.add_argument("results")

    c = sub.add_parser("counties", help="list the counties of a state")
    c.add_argument("--state", default="FL")

    a = p.parse_args(argv)
    from . import states
    from .settings import for_state

    if a.cmd == "counties":
        print("\n".join(states.get(a.state).counties))
        return
    if a.cmd == "export-dashboard":
        from .export import export
        export(a.results, a.dashboard)
        return
    if a.cmd == "imagery-check":
        from .imagery import check_list
        t = check_list(Path(a.results))
        print(f"{len(t)} places written to {Path(a.results) / 'imagery_check.csv'}")
        return
    if a.validation and a.validation.lower() == "none":
        a.validation = None
    s = for_state(a.state)
    if a.mh_units_per_acre:
        s = s.with_(mh_units_per_acre=a.mh_units_per_acre)
    if getattr(a, "road_access", "all") != "all":
        s = s.with_(road_access=a.road_access)
    from .pipeline import run_county, run_counties
    if a.cmd == "run":
        run = run_county(a.county, a.state, a.area, a.root, s, parcels_saved_only=a.saved_only,
                         validation_csv=a.validation, synthetic=a.synthetic)
        print(run.summary.to_string())
        if run.val_scores is not None:
            print(run.val_scores.to_string(index=False))
    else:
        counties = "all" if [x.lower() for x in a.counties] == ["all"] else a.counties
        t = run_counties(counties, a.state, a.root, s, a.area, mh_sensitivity=a.mh_sensitivity,
                         validation_csv=a.validation, parcels_saved_only=a.saved_only)
        print(t[["county", "mh_units_per_acre", "status", "minutes"]].to_string(index=False))


if __name__ == "__main__":
    main()

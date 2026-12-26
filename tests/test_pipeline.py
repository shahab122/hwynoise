import json

import numpy as np
import pandas as pd
import pytest

import hwynoise
from hwynoise.export import export


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    root = tmp_path_factory.mktemp("data")
    return hwynoise.run_county("Broward", synthetic=True, root=root, verbose=False, web_map=False)


def test_synthetic_totals(run):
    s = run.summary["All hotspots"]
    assert s["Hotspots"] == "5"
    assert s["Hotspots passing screening"] == "3"
    assert s["Noisy housing units (≥ 66 dB(A))"] == "301"
    assert set(run.design.status.str.split(":").str[0]) <= {"passes screening", "fails"}


def test_criteria_are_applied(run):
    p = run.design[run.design.passes]
    assert (p.cost_per_benefited <= run.s.criteria.max_cost_per_benefited).all()
    assert (p.max_reduction >= run.s.criteria.design_goal_db).all()


def test_existing_wall_shields(run):
    h = run.homes
    assert h.has_barrier.any()
    assert h[h.has_barrier].leq.median() < h[~h.has_barrier].leq.median()


def test_validation_runs(run, tmp_path):
    h = run.homes.to_crs(4326).sample(40, random_state=1)
    v = pd.DataFrame(dict(study="synthetic", corridor=np.arange(40) % 4, county="Broward", roadway="86999000",
                          lon=h.geometry.x.values, lat=h.geometry.y.values, tnm_leq=run.homes.leq.loc[h.index].values,
                          veh_hr=11200, mt_pct=1.6, ht_pct=2.4, speed_mph=65, walls="existing"))
    val, scores = hwynoise.validate.validate(run, v, verbose=False)
    assert len(val) == 40 and "Physics + random forest" in set(scores.model)


def test_export_dashboard(run, tmp_path):
    res = tmp_path / "results"
    (res / "synthetic_county").mkdir(parents=True)
    for f in run.out.iterdir():
        (res / "synthetic_county" / f.name).write_bytes(f.read_bytes())
    export(res, tmp_path / "site")
    idx = json.load(open(tmp_path / "site" / "data" / "index.json"))
    assert idx["counties"][0]["n_hotspots"] == 5
    hs = json.load(open(tmp_path / "site" / "data" / "synthetic" / "hotspots.geojson"))
    assert isinstance(hs["features"][0]["properties"]["impacted_units"], (int, float))
    # every shape has real coordinates and the county extent is finite longitude/latitude
    import math
    b = idx["counties"][0]["bbox"]
    assert all(math.isfinite(v) for v in b) and -180 <= b[0] < b[2] <= 180 and -90 <= b[1] < b[3] <= 90
    for layer in ("hotspots", "walls", "homes"):
        g = json.load(open(tmp_path / "site" / "data" / "synthetic" / f"{layer}.geojson"))
        assert all(f["geometry"] is not None for f in g["features"]), layer


def test_access_label():
    import pandas as pd
    from hwynoise.states.florida import Florida
    t = pd.DataFrame(dict(ROADWAY=["A", "A", "B", "C", "A"], BEGIN_POST=[0., 7., 0., 0., 9.], END_POST=[5., 9., 2., 1., 12.]))
    acc = pd.DataFrame(dict(ROADWAY=["A", "A", "B"], ACCESS_CON=["3", "1", "1"], BEGIN_POST=[0., 7.944, 1.5], END_POST=[7.944, 30., 2.]))
    lab = list(Florida.access_label(t, acc))
    # A 0-5: none; A 7-9: mostly full (1.056 of 2 mi) ; B: only 0.5 of 2 mi recorded -> not recorded; C: no record; A 9-12: full
    assert lab == ["none", "full", "not recorded", "not recorded", "full"]
    assert list(Florida.access_label(t, None)) == ["not recorded"] * 5


def test_limited_roads_only(tmp_path):
    from dataclasses import replace
    from hwynoise.settings import Settings
    from hwynoise.states.florida import Florida, County, synthetic
    traffic, speed, lanes, *_ = synthetic()
    c = County("FL", "Broward", "86", "EPSG:26917")
    none = traffic[["ROADWAY", "BEGIN_POST", "END_POST", "geometry"]].assign(ACCESS_CON="3")
    r = Florida().roads(c, None, Settings(), raw=(traffic, speed, lanes), access=none, verbose=False)
    assert set(r.road_access) == {"none"}
    import pytest
    from hwynoise.states.florida import NoHighways
    with pytest.raises(NoHighways):
        Florida().roads(c, None, replace(Settings(), road_access="limited"), raw=(traffic, speed, lanes), access=none, verbose=False)


def test_export_keeps_yes_no_with_gaps(tmp_path):
    import json
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point
    from hwynoise.export import clean, write
    g = gpd.GeoDataFrame(dict(ok=pd.Series(["True", float("nan"), "False"], dtype="str")), geometry=[Point(500000, 3370000)] * 3, crs=26916)
    write(clean(g), tmp_path / "x.geojson")
    vals = [f["properties"]["ok"] for f in json.load(open(tmp_path / "x.geojson"))["features"]]
    assert vals == [True, None, False]

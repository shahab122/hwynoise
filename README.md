# hwynoise

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25619897.svg)](https://doi.org/10.5281/zenodo.25619897)

Screening of unprotected residential highway noise hotspots, and of the noise walls that could pass state DOT criteria. Florida is the first state.

**Dashboard:** https://shahab122.github.io/hwynoise/

![Dashboard: Orange County hotspots and candidate walls](docs/dashboard.png)

For each county, hwynoise:

1. estimates worst-hour traffic noise at every home within 300 m of a high-speed highway (55 mph or more and 30,000 vehicles a day; FHWA TNM emission levels, existing walls, rows of homes), and labels each road with FDOT's access control type,
2. groups unprotected homes at or above the state's impact level into hotspots (DBSCAN, weighted by housing units),
3. tests roadside and shoulder walls against the state's feasibility, design-goal and cost criteria,
4. ranks hotspots with Monte Carlo uncertainty, and
5. checks the hotspots against walls the state DOT has already recommended.

**This is a screening model, not FHWA TNM.** A hotspot means unprotected homes that warrant detailed study. It doesn't mean homes confirmed to exceed a criterion, or a site that will get a wall.

## Install

```
pip install "hwynoise[map] @ git+https://github.com/shahab122/hwynoise"
```

Python 3.10 or newer. No GPU is needed.

## Use

Command line:

```
hwynoise run Orange --area test          # an 8 km square around the busiest highway, a few minutes
hwynoise run Orange                      # the whole county
hwynoise run-all Broward Orange Escambia --mh-sensitivity 5 12
hwynoise run-all all                     # every Florida county (first run downloads parcels for all of them)
hwynoise run Okaloosa --road-access limited   # leave out roads without access control (e.g. US 98)
hwynoise export-dashboard hwynoise_data/results dashboard
hwynoise imagery-check hwynoise_data/results
hwynoise run Broward --synthetic         # made-up data, no downloads: checks the installation
```

Python:

```python
import hwynoise
run = hwynoise.run_county("Orange", state="FL", area="county", validation_csv="builtin")
run.summary            # headline numbers by building group
run.design             # every hotspot with its best wall design
run.check              # agreement with FDOT-recommended walls
run.val_scores         # validation against TNM receptors in this county
```

Every model assumption is a field of `hwynoise.Settings`. Change one with `hwynoise.for_state("FL").with_(mh_units_per_acre=12)`. Notebooks for Jupyter, 2i2c or Colab are in `notebooks/`.

Results for each county go to `hwynoise_data/results/<county>_county/`:

| File | Contents |
|---|---|
| `summary_by_group.csv` | Headline numbers for ground-level homes, multi-unit buildings and all hotspots |
| `hotspot_ranking.csv` | Every hotspot: noisy units (with 90% range), levels, rank and top-10 share, best wall, FDOT checks |
| `fdot_check.csv` | Hit rate, enrichment and recall against FDOT-recommended walls |
| `noise_hotspots.gpkg` | Homes, hotspots, candidate walls, missed recommended-wall stretches |
| `hotspot_map.html`, `figures.png` | Interactive map and summary figures |
| `validation_*.csv`, `validation.png` | Validation against TNM, if the county has receptors |

## Florida data and criteria

| Input | Source |
|---|---|
| Traffic (AADT, trucks, K factor), posted speed, lanes | FDOT Transportation Data and Analytics layers |
| Homes | Florida Department of Revenue statewide parcels: land-use code and number of units only |
| Existing and recommended walls | FDOT noise barrier inventory, hosted by UF GeoPlan (FGDL) |
| Criteria | FDOT PD&E Manual Part 2, Chapter 18 (July 31, 2024): 66 dB(A); 5 dB at 2 or more impacted receptors; 7 dB design goal; $64,000 per benefited receptor at $40 per square foot. Shoulder walls up to 14 ft (Standard Plans Index 521-511) |

## Validation

The package ships 863 TNM receptors from three published noise studies (`hwynoise/data/fl_tnm_receptors.csv`):

| Study | Receptors | Bias | RMSE | r |
|---|---|---|---|---|
| Broward: Sawgrass Expressway and Florida's Turnpike | 797 | +1.7 dB | 4.0 dB | 0.80 |
| Orange: SR 429 (independent test) | 66 | +4.2 dB | 4.9 dB | 0.73 |

On SR 429 the bias was largest within 75 m of the road, where the study modeled roadway elevation, terrain and berms that this model leaves out. How the receptors were located is documented in the [florida-noise-hotspots](https://github.com/shahab122/florida-noise-hotspots) archive (v1.0.0, [doi:10.5281/zenodo.25613512](https://doi.org/10.5281/zenodo.25613512)), which accompanies the paper.

## Adding a state

A state needs two things:

1. **Criteria:** an entry in `hwynoise.settings.CRITERIA`, from the state DOT's noise policy.
2. **A data adapter** in `hwynoise/states/`, with `county()`, `roads()`, `parcels()` and `barriers()`. These return roads with worst-hour volumes by vehicle class, parcels with `units`, `mh` and `park`, and barrier lines with `TYPE` and `FED_HEIGHT`. See `states/__init__.py` for the standard form and `states/florida.py` for an example.

A national adapter (HPMS traffic, USA Structures buildings, state barrier layers) is planned.

## Dashboard

`dashboard/` is a static site (MapLibre GL) that reads precomputed results from `dashboard/data/`. Each push to `main` that changes `dashboard/` republishes it through GitHub Actions (Settings > Pages > Source: GitHub Actions). To add counties, run them, then `hwynoise export-dashboard <results> dashboard`, and commit `dashboard/data/`. Preview locally with `cd dashboard && python -m http.server`.

## Citation

If you use hwynoise, please cite the paper and the version you used (see `CITATION.cff`). All versions: [doi:10.5281/zenodo.25619897](https://doi.org/10.5281/zenodo.25619897), which always resolves to the latest release; v0.3.0: [doi:10.5281/zenodo.25643557](https://doi.org/10.5281/zenodo.25643557); v0.1.0: [doi:10.5281/zenodo.25619898](https://doi.org/10.5281/zenodo.25619898). The paper's own code and validation data are archived separately as florida-noise-hotspots v1.0.0, [doi:10.5281/zenodo.25613512](https://doi.org/10.5281/zenodo.25613512).

## License

MIT

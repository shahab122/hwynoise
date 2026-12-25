# Changelog

## 0.1.0 (unreleased)
First package release, built from the notebooks of florida-noise-hotspots v1.0.0 (the paper's code).
- Installable package with a command line (`hwynoise run`, `run-all`, `export-dashboard`, `imagery-check`).
- Results on the synthetic test case match the v1.0.0 notebook exactly (hotspots, walls, ranks, levels).
- State adapters and criteria table, with Florida as the first state.
- `run-all all` screens every Florida county and skips counties without screened highways.
- Florida validation set (863 TNM receptors) shipped with the package.
- Dashboard (static site, GitHub Pages) with Broward, Orange and Escambia.

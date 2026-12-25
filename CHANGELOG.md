# Changelog

## 0.1.0 (2026-12-25)
First package release, built from the notebooks of florida-noise-hotspots v1.0.0 (the paper's code).
- Installable package with a command line (`hwynoise run`, `run-all`, `export-dashboard`, `imagery-check`).
- Results on the synthetic test case match the v1.0.0 notebook exactly (hotspots, walls, ranks, levels).
- State adapters and criteria table, with Florida as the first state.
- `run-all all` screens every Florida county and skips counties without screened highways.
- Florida validation set (863 TNM receptors) shipped with the package.
- Dashboard (static site, GitHub Pages) with Broward, Orange and Escambia.
- Verified on the real Florida data (2i2c): Broward, Orange and Escambia reproduce the v1.0.0 results and validation statistics exactly.
- Dashboard basemap switched to Esri World Light Gray Canvas (CARTO now requires an API key); the page says so when WebGL is off instead of hanging.
- GitHub Actions updated to Node 24 versions.
- Cleaner console messages for the traffic year and for busy roads skipped for having no posted speed.

# Changelog

## 0.3.0 (2026-12-25)
- Wall openings on roads without access control: side streets (Census TIGER/Line roads, via TIGERweb) and driveways (one per parcel whose nearest street is the road itself, from the full parcel file, at least 25 m apart on each side of the road) cut candidate walls into pieces; openings are 20 m for streets and 8 m for driveways, pieces under 15 m are dropped, and the noise model and costs use the walls with their openings. Roads with partial access control get street openings only. Limited-access roads are unaffected. New module `gaps.py`; settings `wall_gaps`, `gap_street_m`, `gap_driveway_m`, `min_wall_piece_m` and others; the access points are saved as layer `access_points` in `noise_hotspots.gpkg`, and each design reports `wall_openings`.
- Dashboard: note in the hotspot panel for roads without access control (openings modelled, or wall assumed continuous for older results); opening count in the popup and the CSV.
- Fix: yes/no columns (FDOT checks) with missing values were exported as text, so the dashboard showed "–" instead of ✓/✗ for Orange and Okaloosa.

## 0.2.0 (2026-12-25)
- Road type: every screened road segment, home and hotspot is labelled with FDOT's access control type (RCI feature 122: full, partial, none, or not recorded). The run prints the miles of each type and lists screened roads without access control.
- New option `--road-access limited` (Settings.road_access) leaves out roads FDOT records as having no access control. The default, `all`, keeps the paper's rule (55 mph and 30,000 vehicles a day).
- Summary table: new row "Hotspots on roads without access control".
- Dashboard: "Road type" filter (limited-access highways / other high-speed roads), access control shown for each hotspot and in the CSV download; wording no longer calls every screened road limited-access.
- Fix: dashboard export could write empty map shapes and infinite county extents on some JupyterHub setups, where PROJ returned infinite coordinates for the NAD83 to WGS84 step. The export now converts with the inverse map projection only (no datum grids) and stops with a clear error if coordinates are not valid longitude/latitude.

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

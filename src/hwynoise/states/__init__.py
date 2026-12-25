"""State data adapters. Each adapter knows where its state's traffic, parcels and barrier data live,
and returns them in the standard form the rest of the package uses:

- roads: lines with ROADWAY, AADT, speed_mph, lanes, n_auto, n_mt, n_ht (vehicles per worst hour)
- parcels: polygons with units, mh, park
- barriers: lines with TYPE ("CONSTRUCTED..." or "RECOMMENDED...") and FED_HEIGHT (ft)
"""
from .florida import Florida

ADAPTERS = {"FL": Florida}


def get(state: str):
    state = state.upper()
    if state not in ADAPTERS:
        raise ValueError(f"No data adapter for state '{state}' yet. Available: {', '.join(ADAPTERS)}")
    return ADAPTERS[state]()

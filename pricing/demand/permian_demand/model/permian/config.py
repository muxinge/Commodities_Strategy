"""Paths and modelling assumptions for the Permian demand model.

Everything marked ASSUMPTION is an estimate that should be replaced with measured data when available.
Footprint: 24 TX Permian counties (see scripts/rrc_common.py) + NM Eddy and Lea. Weather station: Midland, TX.
"""
from pathlib import Path

# ---- paths -------------------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RRC_DIR = DATA / "rrc_processed"          # built by scripts/rrc_*.py from Texas RRC PDQ files
OCD_FILE = DATA / "nm_ocd_eddy_lea_monthly.csv"   # built by `python -m permian ingest-ocd`
OUTPUT = ROOT / "output"

# ---- weather / model windows -------------------------------------------------------------------
LAT, LON = 31.94, -102.20   # Midland International Airport
HDD_BASE_F = 65.0
HORIZON_MONTHS = 6
NORMAL_YEARS = 15           # weather-normal window

# ---- Permian share of each state's EIA sector deliveries (ASSUMPTION) -------------------------
# Residential/Commercial ~ population share (TX Permian counties ~1.8% of TX; NM Eddy+Lea ~6.5% of NM).
# EIA "industrial" excludes lease/plant fuel; the Permian has little non-field industrial load.
SHARE = {
    "Residential": {"Texas": 0.018, "New Mexico": 0.065},
    "Commercial":  {"Texas": 0.018, "New Mexico": 0.065},
    "Industrial":  {"Texas": 0.04,  "New Mexico": 0.50},
}

# ---- Field use ---------------------------------------------------------------------------------
# Texas Permian: lease fuel MEASURED from RRC (disposition code 1) + plant/gathering fuel = PLANT_FUEL_RATE x production.
# New Mexico Permian: MEASURED Eddy+Lea gas (OCD county reports) x (Texas-Permian lease rate + PLANT_FUEL_RATE)  <- rates borrowed from Texas (ASSUMPTION).
# EIA Natural Gas Annual Table S45: TX plant fuel 2024 / TX marketed 2024 (statewide ratio applied to the Permian, ASSUMPTION).
PLANT_FUEL_RATE = 213.156 / 12019.7

COMPONENTS = ["Residential", "Commercial", "Industrial", "Field Use"]
STATES = ["Texas", "New Mexico"]

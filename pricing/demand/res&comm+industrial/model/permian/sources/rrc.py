"""Permian field-use inputs from processed RRC data (made by scripts/rrc_county.py and scripts/rrc_lease_scan.py)."""
import pandas as pd
from .. import config as C
D = C.RRC_DIR

def _ym(s): return pd.to_datetime(s, format="%Y%m")

def lease_fuel():
    """Monthly Permian-Texas lease/field fuel (RRC disposition code 1, gas + casinghead): MCF, and the fuel rate = fuel / gas handled."""
    r = pd.read_csv(D / "permian_gas_disposition_monthly.csv", dtype={"ym": str})
    g = [c for c in r.columns if "GAS_DISP" in c or "CSGD_DISP" in c]
    m = r.groupby("ym")[g].sum(); m.index = _ym(m.index)
    fuel = m["LEASE_GAS_DISPCD01_VOL"] + m["LEASE_CSGD_DISPCDE01_VOL"]
    return fuel.rename("fuel_mcf"), (fuel / m.sum(axis=1)).rename("rate")

def tx_permian_gas():
    """Monthly Permian-Texas gas production (MCF) and share of Texas, from RRC county data."""
    p = pd.read_csv(D / "permian_prod_monthly.csv", index_col=0, parse_dates=True)
    return p["permian_tx_mcf"], p["share"]

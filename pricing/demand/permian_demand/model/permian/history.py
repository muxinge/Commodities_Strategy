"""Builds the Permian demand history: monthly daily-average Bcf/d for each (component, state).

Residential / Commercial / Industrial: EIA state deliveries x assumed Permian share (config.SHARE).
Field Use: measured RRC lease fuel + plant fuel (Texas), measured OCD Eddy+Lea gas x fuel rates (New Mexico).
"""
import pandas as pd
from . import config as C
from .sources import eia, ocd, rrc

STATES = C.STATES

def history():
    """Dict[(component, state)] -> monthly Permian daily-average demand (Bcf/d)."""
    H = eia.load_history()
    out = {}
    for comp, share in C.SHARE.items():
        for st, f in share.items():
            s = H[f"{st} {comp}"].dropna() * f
            out[(comp, st)] = s / s.index.days_in_month
    fuel, rate = rrc.lease_fuel(); gas, _ = rrc.tx_permian_gas()
    fuel = fuel[:fuel.index.max()]; gas = gas.reindex(fuel.index); days = fuel.index.days_in_month
    out[("Field Use", "Texas")] = (fuel + gas * C.PLANT_FUEL_RATE) / 1e6 / days            # MCF -> Bcf/d
    nm = ocd.nm_permian_gas() / 1e6                                                        # MCF -> Bcf/month
    nm = nm[nm.index.isin(rate.index)]
    out[("Field Use", "New Mexico")] = nm * (rate.reindex(nm.index) + C.PLANT_FUEL_RATE) / nm.index.days_in_month
    return out

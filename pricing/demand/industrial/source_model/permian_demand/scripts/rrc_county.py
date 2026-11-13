"""Permian vs Texas monthly gas production (MCF) from RRC PDQ OG_COUNTY_CYCLE. Usage: python -I rrc_county.py <pdq_dir> <out_csv>"""
import sys, pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from rrc_common import PERMIAN_TX, SEP
pdq, out = Path(sys.argv[1]), Path(sys.argv[2])
d = pd.read_csv(pdq / "OG_COUNTY_CYCLE_DATA_TABLE.dsv", sep=SEP, dtype=str, quoting=3,
                usecols=["COUNTY_NAME", "CYCLE_YEAR_MONTH", "CNTY_GAS_PROD_VOL", "CNTY_CSGD_PROD_VOL"])
for c in ("CNTY_GAS_PROD_VOL", "CNTY_CSGD_PROD_VOL"): d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0)
d["gas"] = d["CNTY_GAS_PROD_VOL"] + d["CNTY_CSGD_PROD_VOL"]
d["permian"] = d["COUNTY_NAME"].str.strip().isin(PERMIAN_TX)
m = d.groupby("CYCLE_YEAR_MONTH").apply(lambda g: pd.Series({"texas_mcf": g.gas.sum(), "permian_tx_mcf": g.loc[g.permian, "gas"].sum()}), include_groups=False)
m["share"] = m.permian_tx_mcf / m.texas_mcf
m.index = pd.to_datetime(m.index, format="%Y%m")
m.to_csv(out)
print(m[m.index >= "2022-01-01"].iloc[::6].round(3))
print("counties matched:", sorted(d.loc[d.permian, "COUNTY_NAME"].str.strip().unique()))
print("missing:", sorted(set(PERMIAN_TX) - set(d.COUNTY_NAME.str.strip())))

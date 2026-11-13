"""Two passes over big RRC PDQ files (read-only):
 1) OG_COUNTY_LEASE_CYCLE -> set of leases that report production in Permian counties (2016+)
 2) OG_LEASE_CYCLE_DISP   -> monthly gas disposition by code for those leases
Usage: python -I rrc_lease_scan.py <pdq_dir> <out_dir>"""
import sys, time, pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from rrc_common import PERMIAN_TX, SEP
pdq, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(exist_ok=True)
t0 = time.time(); START = "201601"
def log(*a): print(f"[{time.time()-t0:6.0f}s]", *a, flush=True)

keys = set(); n = 0
for ch in pd.read_csv(pdq / "OG_COUNTY_LEASE_CYCLE_DATA_TABLE.dsv", sep=SEP, dtype=str, quoting=3, chunksize=2_000_000,
                      usecols=["OIL_GAS_CODE", "DISTRICT_NO", "LEASE_NO", "CYCLE_YEAR_MONTH", "COUNTY_NAME"]):
    n += len(ch)
    ch = ch[(ch.CYCLE_YEAR_MONTH >= START) & ch.COUNTY_NAME.str.strip().isin(PERMIAN_TX)]
    keys.update((ch.OIL_GAS_CODE + "|" + ch.DISTRICT_NO + "|" + ch.LEASE_NO).unique())
    if (n // 2_000_000) % 5 == 0: log(f"pass1 rows {n/1e6:.0f}M, leases {len(keys)}")
log(f"pass1 done: {len(keys)} Permian leases from {n/1e6:.0f}M rows")
pd.Series(sorted(keys), name="lease_key").to_csv(out / "permian_leases.csv", index=False)

gas = [f"LEASE_GAS_DISPCD{c}_VOL" for c in ("01","02","03","04","05","06","07","08","09","99")]
csg = [f"LEASE_CSGD_DISPCDE{c}_VOL" for c in ("01","02","03","04","05","06","07","08","99")]
cols = ["OIL_GAS_CODE", "DISTRICT_NO", "LEASE_NO", "CYCLE_YEAR_MONTH"] + gas + csg
parts = []; n = 0
for ch in pd.read_csv(pdq / "OG_LEASE_CYCLE_DISP_DATA_TABLE.dsv", sep=SEP, dtype=str, quoting=3, chunksize=1_000_000, usecols=cols):
    n += len(ch)
    ch = ch[ch.CYCLE_YEAR_MONTH >= START]
    ch = ch[(ch.OIL_GAS_CODE + "|" + ch.DISTRICT_NO + "|" + ch.LEASE_NO).isin(keys)]
    if len(ch):
        v = ch[gas + csg].apply(pd.to_numeric, errors="coerce").fillna(0)
        v["ym"] = ch.CYCLE_YEAR_MONTH.values; v["og"] = ch.OIL_GAS_CODE.values
        parts.append(v.groupby(["ym", "og"]).sum())
    if (n // 1_000_000) % 10 == 0: log(f"pass2 rows {n/1e6:.0f}M")
r = pd.concat(parts).groupby(level=[0, 1]).sum()
r.to_csv(out / "permian_gas_disposition_monthly.csv")
log("pass2 done", len(r), "rows")

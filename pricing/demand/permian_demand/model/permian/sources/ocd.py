"""New Mexico Permian (Eddy + Lea) gas production from OCD "County Production and Injection Summary by Month" reports.

Get the reports from OCD Permitting > Reporting > Production > County Production and Injection Summary (one county at a time,
all years) and save them anywhere (they are HTML tables with an .xls extension). Then run:
    python -m permian ingest-ocd <eddy_file> <lea_file>
"""
import io
import pandas as pd
from .. import config as C

COLS = ["Year", "Month", "oil", "gas", "cbm", "water", "co2", "inj_water", "inj_gas", "inj_co2", "inj_other"]

def parse_report(path, county):
    """One OCD county report (HTML tables, one per year) -> DataFrame[county, date, oil, gas, inj_gas] in raw units (gas in MCF)."""
    html = open(path, encoding="utf-8", errors="ignore").read()
    out = []
    for t in pd.read_html(io.StringIO(html)):
        if t.shape[1] != len(COLS): continue
        t = t.copy(); t.columns = COLS
        t = t[pd.to_numeric(t.Year, errors="coerce").notna() & pd.to_numeric(t.Month, errors="coerce").between(1, 12)]
        t["county"] = county; out.append(t)
    d = pd.concat(out); d[["Year", "Month"]] = d[["Year", "Month"]].astype(int)
    d["date"] = pd.to_datetime(dict(year=d.Year, month=d.Month, day=1))
    for k in ("oil", "gas", "inj_gas"): d[k] = pd.to_numeric(d[k], errors="coerce")
    return d[["county", "date", "oil", "gas", "inj_gas"]]

def ingest(eddy_path, lea_path, out=C.OCD_FILE):
    d = pd.concat([parse_report(eddy_path, "Eddy"), parse_report(lea_path, "Lea")]).sort_values(["county", "date"])
    out.parent.mkdir(exist_ok=True); d.to_csv(out, index=False)
    return d

def nm_permian_gas():
    """Measured Eddy + Lea gas produced, MCF/month. The latest (partial) reporting month is dropped."""
    d = pd.read_csv(C.OCD_FILE, parse_dates=["date"])
    g = d.groupby("date")["gas"].sum()
    return g[g.index < g.index.max() - pd.offsets.MonthBegin(1)]

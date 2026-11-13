"""Download RRC month-end working gas for two Far West storage fields and EIA Texas context."""
import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

from pypdf import PdfReader

RRC = "https://www.rrc.texas.gov/gas-services/publications-statistics/gas-storage-statistics/"
EIA = "https://www.eia.gov/dnav/ng/hist/n5020tx2m.htm"


def get(url):
    return subprocess.check_output(["curl","--fail","--silent","--show-error","--location","--max-time","60","--retry","2",url])


def field_inventory(text, county):
    # After county: max withdrawal rate, current stock, prior-year stock, year-on-year delta, preliminary stock.
    county_pattern=r"\s*".join(county)
    field="keystone" if county=="Winkler" else "waha"
    rows=[line for line in text.splitlines() if field in re.sub(r"\s+","",line.lower()) and re.search(county_pattern,line,re.I)]
    if len(rows)!=1:
        raise ValueError(f"Expected one storage row for {county}: {rows}")
    tail=re.split(county_pattern,rows[0],flags=re.I)[-1]
    nums=re.findall(r'\(?[\d,]+\)?|[-–]',tail)
    if nums and all(n in ("-","–") for n in nums):
        return None
    if len(nums)<4 or nums[0] in ("-","–"):
        raise ValueError(f"Ambiguous facility report: {rows[0]}")
    if nums[1] in ("-","–"):
        return None
    return int(nums[1].replace(",",""))


def refresh(out):
    out.mkdir(parents=True,exist_ok=False)
    links=re.findall(r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>\s*([A-Za-z]+\s+20\d\d)[^<]*</a>',get(RRC).decode(),re.I)
    entries={}
    for url,label in links:
        month=datetime.strptime(label,"%B %Y").strftime("%Y-%m")
        if month >= "2022-02":
            entries[month]=urljoin(RRC,url)
    if len(entries)<36:
        raise ValueError("Incomplete RRC report index")
    def parse(item):
        m,url=item
        raw=get(url)
        txt=PdfReader(io.BytesIO(raw)).pages[0].extract_text(extraction_mode="layout")
        try:
            values=[field_inventory(txt,county) for county in ("Winkler","Reeves")]
        except ValueError as exc:
            raise ValueError(f"{m} {exc}") from exc
        return [m,*values,url,hashlib.sha256(raw).hexdigest()]
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows=list(pool.map(parse,sorted(entries.items())))
    with (out/"rrc_monthly.csv").open("w") as f:
        w=csv.writer(f,lineterminator="\n");w.writerow(["month","keystone_mmcf","waha_mmcf","url","pdf_sha256"]);w.writerows(rows)
    # State-level EIA working gas is a scale cross-check, separate from the facility model.
    data=get(EIA); state=[]
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>',data.decode(),re.S|re.I):
        cells=[re.sub(r"<[^>]+>","",c).replace("&nbsp;","").strip() for c in re.findall(r'<td\b[^>]*>(.*?)</td>',row,re.S|re.I)]
        if len(cells)==13 and re.fullmatch("20[0-9]{2}",cells[0]) and cells[0]>="2022":
            for i,v in enumerate(cells[1:],1):
                if re.fullmatch("[0-9,]+",v):
                    state.append([f"{cells[0]}-{i:02}",int(v.replace(",",""))/1000])
    if not state:
        raise ValueError("Unexpected EIA series layout")
    with (out/"eia_texas_context.csv").open("w") as f:
        w=csv.writer(f,lineterminator="\n");w.writerow(["month","texas_working_stock_bcf"]);w.writerows(state)
    (out/"sources.json").write_text(json.dumps({"collected_at_utc":datetime.now(timezone.utc).isoformat(),
          "rrc_index":RRC,"eia_texas_context":EIA,"eia_html_sha256":hashlib.sha256(data).hexdigest()},indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("output",type=Path);refresh(p.parse_args().output)

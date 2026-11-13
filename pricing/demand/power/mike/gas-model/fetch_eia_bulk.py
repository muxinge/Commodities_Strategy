#!/usr/bin/env python3
"""Download the EIA-860 and EIA-923 workbooks this model reads.

These used to be committed -- 93 MB of zips plus their already-extracted
sheets, the same public data stored three times. They are fetched on demand
instead, into the exact paths the model already expects:

    downloads/x860/2___Plant_Y2025.xlsx
    downloads/x860/3_1_Generator_Y2025.xlsx
    downloads/x923/EIA923_Schedules_2_3_4_5_M_12_2025_Final.xlsx

Those three are the only files `build_far_west_inputs.py` and `model_mike.py`
open; the other sixteen that were committed were never read.

    python fetch_eia_bulk.py            # fetch anything missing
    python fetch_eia_bulk.py --force    # re-download even if present

The archives are large (~23 MB and ~22 MB) so they are cached under
downloads/ and skipped when the extracted sheets are already in place.
downloads/ is git-ignored.
"""
import argparse
import re
import urllib.request
import zipfile
from pathlib import Path

YEAR = 2025
DOWNLOADS = Path(__file__).parent / "downloads"
AGENT = {"User-Agent": "Mozilla/5.0"}

SOURCES = {
    "x860": dict(
        url=f"https://www.eia.gov/electricity/data/eia860/xls/eia860{YEAR}.zip",
        archive=DOWNLOADS / "eia860" / f"eia860_{YEAR}.zip",
        # Matched case-insensitively against the zip's member names.
        wanted=[f"2___Plant_Y{YEAR}.xlsx", f"3_1_Generator_Y{YEAR}.xlsx"],
    ),
    "x923": dict(
        url=f"https://www.eia.gov/electricity/data/eia923/xls/f923_{YEAR}.zip",
        archive=DOWNLOADS / "eia923" / "eia923.zip",
        wanted=[f"EIA923_Schedules_2_3_4_5_M_12_{YEAR}_Final.xlsx"],
    ),
}


def download(url, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=300) as response:
        destination.write_bytes(response.read())
    return destination.stat().st_size


def extract(archive, wanted, out_dir):
    """Pull the wanted sheets out of the archive, ignoring folder nesting."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    with zipfile.ZipFile(archive) as zf:
        members = {Path(n).name.lower(): n for n in zf.namelist()}
        for name in wanted:
            member = members.get(name.lower())
            if member is None:
                raise FileNotFoundError(
                    f"{name} not in {archive.name}; EIA may have renamed it. "
                    f"Members: {sorted(members)[:8]}"
                )
            (out_dir / name).write_bytes(zf.read(member))
            written.append(name)
    return written


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true",
                        help="re-download and re-extract even if files exist")
    args = parser.parse_args()

    for folder, source in SOURCES.items():
        out_dir = DOWNLOADS / folder
        missing = [n for n in source["wanted"] if not (out_dir / n).exists()]
        if not missing and not args.force:
            print(f"{folder}: already present ({len(source['wanted'])} files)")
            continue
        archive = source["archive"]
        if args.force or not archive.exists():
            print(f"{folder}: downloading {source['url']}")
            size = download(source["url"], archive)
            print(f"{folder}: {size / 1e6:.1f} MB")
        for name in extract(archive, source["wanted"], out_dir):
            print(f"{folder}: extracted {name}")


if __name__ == "__main__":
    main()

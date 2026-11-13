"""Download the G-3 report series and write the facility inventory history.

    python src/refresh.py data_cache/reports runs/history

Pure composition over fetch.download and history.build_history; the logic
lives in those modules, under test.
"""
import argparse
import re
from pathlib import Path

from fetch import download
from history import build_history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path, help="where report PDFs are kept")
    parser.add_argument("output", type=Path, help="where to write the history")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use only reports already cached, without touching the network",
    )
    args = parser.parse_args()

    if args.offline:
        reports = {
            re.search(r"g3-(\d{4}-\d{2})", path.name).group(1): path
            for path in sorted(args.cache.glob("g3-*.pdf"))
        }
    else:
        reports = download(args.cache)
    history = build_history(reports)

    args.output.mkdir(parents=True, exist_ok=True)
    history.to_csv(args.output / "facility_history.csv", index=False)
    print(f"{len(reports)} reports -> {len(history)} facility-months")
    print(f"wrote {args.output / 'facility_history.csv'}")


if __name__ == "__main__":
    main()

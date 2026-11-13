"""Command line: python -m permian <command>

  forecast      fit, backtest and forecast; writes the forecast CSV/XLSX and the HTML report
  backtest      everything in `forecast` plus the backtest/gap-audit report
  ingest-ocd    build data/nm_ocd_eddy_lea_monthly.csv from two saved OCD county reports
"""
import argparse, warnings


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m permian", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("forecast"); sub.add_parser("backtest")
    oc = sub.add_parser("ingest-ocd"); oc.add_argument("eddy"); oc.add_argument("lea")
    a = ap.parse_args(argv)
    warnings.filterwarnings("ignore")
    if a.cmd == "forecast":
        from . import forecast; forecast.run()
    elif a.cmd == "backtest":
        from . import backtest; backtest.run()
    else:
        from .sources import ocd
        d = ocd.ingest(a.eddy, a.lea); print(f"Wrote {len(d)} rows; latest month {d.date.max():%b-%Y}")

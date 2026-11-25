"""
Risk & Measurement model entry point.

The implementation lives in risk/risk_measurement/ (see its README). This file keeps
the original risk/risk_model.py slot working:

    python risk/risk_model.py [--prices ... --positions ... --signals ...]

or from Python:

    from risk_measurement import run_risk
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from risk_measurement import *  # noqa: E402,F401,F403
from risk_measurement.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()

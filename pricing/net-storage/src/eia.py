"""EIA state-level underground storage working gas.

New Mexico matters and the RRC cannot see it: Texas has no jurisdiction there.
At 39.3 Bcf (August 2026) New Mexico holds more than three times the entire
Texas Permian footprint of 12.4 Bcf, so leaving it out of a Permian balance
is a material omission.

It comes with a caveat that cannot be resolved from public EIA data. The
series is **statewide**, and New Mexico's storage spans both the Permian
(Eddy/Lea) and the San Juan Basin in the northwest, which serves El Paso's
northern system and the Four Corners rather than Waha. EIA publishes no
field-level breakdown -- its annual capacity report stops at the state, and it
files New Mexico under the Mountain region, which is a reporting convention
and says nothing about Waha connectivity. So this series is carried as its own
labelled input and the backtest scores the balance with and without it,
instead of assuming a split.

All New Mexico storage is in depleted fields, with no salt caverns, so it
cycles seasonally rather than fast -- unlike Keystone, Salado and WAHA.
"""
import re

import pandas as pd

STATES = {
    "new_mexico": "https://www.eia.gov/dnav/ng/hist/n5020nm2m.htm",
    "texas": "https://www.eia.gov/dnav/ng/hist/n5020tx2m.htm",
}
ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.S | re.I)
CELL = re.compile(r"<td\b[^>]*>(.*?)</td>", re.S | re.I)
MONTHS_PER_ROW = 12


def parse_state_series(html):
    """Monthly working gas in Bcf, indexed by period."""
    values = {}
    for row in ROW.findall(html):
        cells = [
            re.sub(r"<[^>]+>", "", cell).replace("&nbsp;", "").strip()
            for cell in CELL.findall(row)
        ]
        if len(cells) != MONTHS_PER_ROW + 1 or not re.fullmatch(r"(19|20)\d\d", cells[0]):
            continue
        for month, value in enumerate(cells[1:], start=1):
            if re.fullmatch(r"[\d,]+", value):
                period = pd.Period(f"{cells[0]}-{month:02d}", freq="M")
                values[period] = int(value.replace(",", "")) / 1000
    if not values:
        raise ValueError("no monthly rows found; the EIA page layout changed")
    return pd.Series(values, name="working_gas_bcf").sort_index()

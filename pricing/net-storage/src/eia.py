"""EIA state-level underground storage working gas.

New Mexico matters and the RRC cannot see it: Texas has no jurisdiction there.
At 39.3 Bcf (August 2026) New Mexico holds more than three times the entire
Texas Permian footprint of 12.4 Bcf, so leaving it out of a Permian balance
is a material omission.

The series is **statewide**, and the obvious worry is that a statewide
figure mixes in storage serving the San Juan Basin and the Four Corners
rather than Waha. It does not, and no basin split is needed: New Mexico has
exactly two storage fields, Washington Ranch in Eddy and Grama Ridge in Lea,
and **both are Permian**. There is no San Juan Basin storage. The two
fields' working capacity sums to 59,738 MMcf, which is *exactly* the EIA
statewide capacity figure -- and that identity is what proves the statewide
series covers these two fields and nothing else. See "New Mexico needs no
basin split" in README.md for the full refutation and the capacity sources.

So the EIA statewide series *is* the Permian New Mexico series, and it is
treated as such -- not as a proxy for one. What remains unresolved is
narrower and is about vintages, not geography: EIA publishes no per-vintage
dates for state series, so when each month became *available* has to be
assumed (`benchmarks.EIA_ASSUMED_LAG_MONTHS`), and this export is a single
current snapshot, so revisions cannot be undone. The series is still carried
as its own labelled input and the backtest can score with and without it
(`backtest.score(extra=None)`), as a robustness check on those two
assumptions rather than on the basin question.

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

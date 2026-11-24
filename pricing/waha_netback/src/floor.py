"""The economic shut-in floor — how negative Waha can rationally go.

Permian gas is **associated**: it comes up because someone is drilling for
oil, not for gas. So a producer facing a negative gas price is not choosing
between selling gas and not selling gas; they are choosing between selling
the oil that carries it and shutting the well. Avoiding one marginal Mcf
means forgoing `oil_netback / GOR` dollars of oil revenue, and that number is
the most negative price at which producing is still rational:

    floor ($/MMBtu) = -(oil_netback $/bbl
                       / (GOR Mcf_wet/bbl x DRY_FACTOR)) / MMBTU_PER_MCF

Both terms are in the repo already, so this is a measurement rather than a
calibration: EIA's STEO publishes Permian crude and Permian marketed gas, and
their ratio is the GOR. At a $60/bbl netback the floor is about -$16.90,
after the dry-gas shrink that puts the oil loss over the gas actually sold.

**This floor explains the historical record, and it is an UNEXERCISED GUARD
on the forecast.** Both halves have been measured, and the second is weaker
than this module used to claim.

The record first. **-$9.52 is the worst DAILY print** in the 500-print spot
history, and the worst monthly mean is **-$5.895** (2026-04) -- a distinction
this module of all modules has to get right, since its whole purpose is an
aggregation-and-units trap. Both sit *above* the floor, so no producer had
reason to curtail and none did.

The forecast second. The claim here used to be that a basis slope fitted on
the observed utilisation range reaches an impossible **-$18.01** at 94.5%
utilisation, below the floor, and that the simulation is therefore rescued by
clipping. **That figure does not reproduce on this panel.** Regressing the
monthly price on utilisation and reading it at 94.5% gives **-$1.48** on all
25 months, **-$1.66** day-weighted, **-$8.64** on the non-summer months and
**-$8.88** non-summer day-weighted -- the last being the steepest honest
reading, and the one a winter forecast rides. Not one is below -$16.90, and
at u = 1.00 the deepest of the four is still only -$11.79. (-$18.01 is
probably a third figure inherited from the 108-row origin-horizon panel, 18
delivery months duplicated across 6 horizons; two others were caught the same
way.)

So the floor bounds an extrapolation that **nothing currently reaches**. That
is a real job -- without it there is no bound at all on utilisation the price
history has never seen, and a model extrapolating a logit to 94% needs one --
but it is a guard that has never been exercised, not the thing holding an
impossible number up. The simulation's own deepest draw is a basis of
-$8.8952, which needs a forward below -$4.00 before the clip can fire at all.

Rising GOR compresses the mechanism over time -- the same oil revenue spread
over more gas means lower willingness-to-pay per Mcf, so the floor rises
*toward* zero and curtailment arrives sooner rather than prices going ever
deeper.

THE UNITS TRAP, which is the whole reason this module has tests
---------------------------------------------------------------
`eia_permian_steo.csv` has a column named **`crude_mbd`** whose values are in
**MILLIONS** of barrels per day, not thousands. Its own `unit` column says
"million barrels per day" (values sit around 7.3, which is Permian crude in
millions; 7.3 thousand b/d would be a rounding error). Read the name instead
of the unit and:

    GOR  = 4487 Mcf/bbl   instead of   4.49
    floor = -$0.01/MMBtu  instead of   -$16.90

A floor of -$0.01 still runs, still looks like a floor, and silently removes
the only bound this price model has on extrapolation. Nothing downstream
would raise. That is why `_read_release` checks the `unit` string rather than
trusting the column name, and refuses a release that disagrees.

In the formula the 1e6 factors cancel -- Bcf/d is 1e6 Mcf/d and million bbl/d
is 1e6 bbl/d -- which is exactly the point, and why the error is invisible in
the arithmetic. It is only visible in the magnitude of the answer.
"""
from __future__ import annotations

import functools
import importlib.util
import sys
from pathlib import Path

import pandas as pd

_PRICING_DIR = Path(__file__).resolve().parents[2]


@functools.lru_cache(maxsize=1)
def dry_shrink() -> float:
    """Marketed gas that reaches a pipeline, as a fraction, from its one source.

    Read from `pricing/supply/fetch.py` rather than copied, so there is no
    second constant to drift. The floor needs it because the GOR is Mcf of
    MARKETED gas per barrel while Waha settles on DRY pipeline gas.
    """
    spec = importlib.util.spec_from_file_location(
        "floor_supply_fetch", _PRICING_DIR / "supply" / "fetch.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["floor_supply_fetch"] = module
    spec.loader.exec_module(module)
    return float(module.DRY_FACTOR)

#: Energy content of a thousand cubic feet of natural gas, MMBtu per Mcf.
#: The GOR is per Mcf and Waha settles in $/MMBtu, so this conversion is
#: load-bearing: dropping it overstates the floor's depth by 3.7%.
MMBTU_PER_MCF = 1.037

#: ASSUMPTION, not a measurement. The wellhead netback a Permian producer
#: realises on a barrel, $/bbl -- WTI less gathering, transport and the
#: quality/location differential. No source in this repo measures it, so it
#: is stated here to be argued with, and every caller can override it. The
#: floor is linear in it: -$11.27 at $40, -$16.90 at $60, -$22.53 at $80.
OIL_NETBACK_USD_BBL = 60.0

#: EIA Short-Term Energy Outlook, Permian region. This component is layer 2
#: over net_exports' gas balance and already depends on that component, so
#: the reference release is read in place rather than copied -- a second copy
#: is a copy that can go stale against the one the balance is built on.
STEO_CSV = (
    Path(__file__).resolve().parents[2]
    / "net_exports"
    / "reference_capacity_balance"
    / "data"
    / "eia_permian_steo.csv"
)

#: The series this module needs out of the long-format release, and the unit
#: string each one must carry. Checked, not assumed: see the units trap in
#: the module docstring.
REQUIRED_UNITS = {
    "marketed_gas_bcfd": "billion cubic feet per day",
    "crude_mbd": "million barrels per day",
}

#: Months averaged into the GOR. The ratio drifts -- 3.84 at the start of the
#: release, 4.49 at the end -- so a single month is noise and the full
#: history is stale. Twelve months is one gas year, which also averages out
#: the seasonality in both legs.
TRAILING_MONTHS = 12


def _read_release(release: str | Path | None = None) -> pd.DataFrame:
    """The STEO release, pivoted wide on `series`, with its units verified.

    The release is long-format (`period,series,value,unit`), so it has to be
    pivoted before the two legs can be divided. The unit check is the point
    of this function: `crude_mbd` is named thousands and holds millions, and
    the file's own `unit` column is the only thing that says so.
    """
    path = Path(STEO_CSV if release is None else release)
    frame = pd.read_csv(path)

    for series, expected in REQUIRED_UNITS.items():
        rows = frame[frame["series"] == series]
        if rows.empty:
            raise ValueError(
                f"{path.name} carries no `{series}` rows, so the gas-oil "
                f"ratio cannot be measured from it."
            )
        units = set(rows["unit"].dropna().unique())
        if units != {expected}:
            raise ValueError(
                f"{path.name} reports `{series}` in {sorted(units)}, not "
                f"'{expected}'. Despite its name, `crude_mbd` has always held "
                f"MILLIONS of barrels per day; reading it as thousands gives "
                f"a GOR of 4487 Mcf/bbl and a floor of -$0.01/MMBtu, which "
                f"bounds nothing and would not raise anywhere downstream. "
                f"Rescale this release to the units above before using it."
            )

    wide = frame.pivot(index="period", columns="series", values="value")
    return wide.sort_index()


def gor(release: str | Path | None = None) -> float:
    """Permian gas-oil ratio, Mcf of marketed gas per barrel of crude.

    The trailing-twelve-month mean of `marketed_gas_bcfd / crude_mbd`. Both
    legs are published at a scale of 1e6 -- Bcf/d is 1e6 Mcf/d, million bbl/d
    is 1e6 bbl/d -- so the factors cancel and the ratio is already in Mcf per
    barrel. That cancellation is why misreading `crude_mbd` as thousands
    produces a clean, plausible-looking 4487 rather than an obvious error;
    see the units trap in the module docstring.

    Currently 4.49, up from 3.84 at the start of the release. That rise is
    not incidental: it is the Permian gassing up as wells age, and it raises
    the floor toward zero over the forecast horizon.

    **"Trailing" means trailing the release, not trailing today.** STEO
    publishes actuals and a projection in one file, and its last twelve months
    -- the window this averages -- currently sit entirely in the PROJECTION
    period (2027-01..2027-12), not in observed history. That is deliberate,
    not an oversight: the floor bounds a forward price forecast, so the
    relevant ratio is the one expected in the months being forecast, not the
    one measured in months already settled. Averaging the release's first
    twelve months, which are actuals, would give 3.84 and a floor of -$15.07.

    The consequence to carry downstream: **-$16.90 is not a constant of
    nature.** It is one number read off one STEO vintage, and it moves
    whenever EIA revises its Permian crude or marketed-gas projection.
    """
    wide = _read_release(release)
    ratio = (wide["marketed_gas_bcfd"] * 1e6) / (wide["crude_mbd"] * 1e6)
    trailing = ratio.dropna().tail(TRAILING_MONTHS)
    if len(trailing) < TRAILING_MONTHS:
        raise ValueError(
            f"only {len(trailing)} month(s) of overlapping gas and crude in "
            f"the release; the gas-oil ratio is a {TRAILING_MONTHS}-month "
            f"mean and a shorter window is a different number."
        )
    return float(trailing.mean())


def shut_in_floor(
    oil_netback: float = OIL_NETBACK_USD_BBL,
    gor_value: float | None = None,
) -> float:
    """The most negative Waha OUTRIGHT price at which producing is still
    rational, $/MMBtu.

    Shutting in avoids the negative gas price but forgoes the oil the gas
    came up with, so the cost of avoiding a marginal Mcf is `oil_netback /
    GOR` dollars, converted from per-Mcf to per-MMBtu. Below that, shutting
    in pays; above it, eating the negative price pays, which is why -$9.52
    printed on a day, and -$5.895 as a monthly mean, without production
    stopping.

    **Outright, not basis.** The producer weighs what the gas actually
    fetches at the wellhead against the oil revenue forgone, and what it
    fetches is Henry Hub plus the basis, not the basis alone. So callers clip
    `hh_forward + basis` at this number, which is what `price.simulate` does:
    at a $3.00 forward this -$16.90 floor corresponds to a basis floor of
    about -$15.89, and it moves with the forward while the outright floor
    does not. Clipping the basis at -$16.90 instead would bound the model
    $3 too tight and would make the bound depend on Henry Hub, which plays no
    part in the shut-in decision.

    `oil_netback` is an assumption (see `OIL_NETBACK_USD_BBL`) and the floor
    is linear in it, so sweep it rather than defending one value.
    `gor_value` overrides the measured ratio -- pass a forward GOR to see the
    floor rise toward zero as the basin gasses up.
    """
    ratio = gor() if gor_value is None else float(gor_value)
    if ratio <= 0:
        raise ValueError(
            f"gas-oil ratio of {ratio} Mcf/bbl is not physical: associated "
            f"gas means every barrel carries some gas, and a zero or "
            f"negative ratio would make the floor infinite or positive."
        )
    # `ratio` is Mcf of MARKETED gas per barrel, but Waha is a pipeline
    # interconnect index: it settles on processed gas in $/MMBtu of DRY gas,
    # and the NGLs in that wet stream are sold at NGL prices rather than at
    # the gas index. So the oil loss is spread over the gas that is actually
    # SOLD at Waha -- `ratio * dry_shrink()` Mcf -- not over every wet Mcf
    # produced. Without the shrink the floor was 23.7% too shallow, and too
    # shallow is the failure that matters for a lower bound: it claims
    # producers shut in sooner than they would.
    return -(oil_netback / (ratio * dry_shrink())) / MMBTU_PER_MCF

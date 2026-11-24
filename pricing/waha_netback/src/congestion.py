"""`q(u, summer)` — how often a month's pipeline binds, not whether it binds.

Layer 1 produces a monthly gas balance; this module turns one month's
pipeline utilisation into the **fraction of that month's days** that print a
negative Waha price. That fraction, not a binary verdict, is the right object
because the month is not the unit of congestion. Takeaway binds on the days
when nominations exceed operationally available capacity — a maintenance
window, a cold snap, a processing outage — and a month at 82% utilisation is
not a month that is 82% congested; it is a month with some binding days and
some clear ones. Collapsing that to "binds / does not bind" throws away the
only quantity the downstream price distribution can actually use.

WHY SEASON IS INSIDE q RATHER THAN BOLTED ON AFTERWARDS
-------------------------------------------------------
Because a `q` without it misreads the top of the panel, and the top of the
panel is the part the forecast horizon sits above. Summer 2026 ran 84.9% and
86.4% utilisation — the two highest months in the whole 56-month panel — with
**zero** negative days. A q fitted on utilisation alone puts those two months
at 0.503 and 0.631, which through the basis line in `price.py` prices them at
-$0.22 and -$1.02 against the +$1.75 and +$2.00 they actually printed. The
seasoned curve puts them at 0.307 and 0.439, which is still too high and is
reported as too high in the regression guard, but it does not price the
panel's two calmest high-utilisation months below zero.

The mechanism is not subtle. Summer is when Permian gas has somewhere else to
go: ERCOT and Desert Southwest power burn peak with the heat, pulling gas out
of the basin on the demand side of the same pipes, while spring and autumn
maintenance seasons are when capacity itself comes down. So the same physical
utilisation means something different in August than in March, and a curve
that cannot say so will keep making the August error. Day-weighted over this
panel, summer prints 74 negative days out of 375 (19.7%) against 188 out of
760 (24.7%) otherwise.

THE EVIDENCE FOR THAT DECISION IS REAL AND IS WEAKER THAN THIS MODULE CLAIMED
------------------------------------------------------------------------------
This section used to argue that dropping the season term collapses the
utilisation slope **from 40.9 to 7.8** and pushes the half-binding point out
**to 105% utilisation** — a level no pipeline system can reach, i.e. a curve
saying congestion never arrives. **That reading was a 25-month artefact and
it does not reproduce.** Refitting this panel with `summer` forced False —
`fit(panel.assign(summer=False))`, which anyone can run in one line — moves
the slope from **37.07 to 33.96**, an 8% flattening rather than a collapse,
and moves the half-binding point from **82.5% to 84.8%**. 2026-08 reached
86.4%, so the seasonless curve now says congestion arrives at a utilisation
this panel has actually observed. The old argument is simply gone.

What is left, measured on the same two fits:

- the day-weighted R² **on the share scale** — the scale the predicted
  quantity lives on — goes from **0.218 to -0.009**. The seasonless curve is
  worse than a flat line at the panel's mean share. On the logit scale the
  regression actually minimises on, the same comparison is **0.282 against
  0.245**, a much smaller gap. Both are quoted, because quoting only the
  share-scale figure would be the same mistake this section is correcting;
- the two summer 2026 months above. They are the panel's extreme and they are
  the months the forecast horizon most resembles, and the seasonless curve
  prices both of them below zero;
- the backtest's own seasonless control, which `backtest.py` computes on every
  run rather than quoting: **47/56 covered against the shipped 50/56**. Three
  months on 56 is about 1.3 binomial standard errors, and on the 25-month
  panel this control ranked the *seasonless* curve first. It is a direction,
  not a result.

So the design decision stands, on one clear share-scale result, two decisive
months and a coverage control inside its own noise — not on a slope that
collapses. The regression guard is
`test_the_summer_2026_months_are_not_predicted_mostly_to_bind`, and its own
margin has narrowed: q 0.307 and 0.439 against a realised share of zero,
where the 25-month fit put both below 0.35.

WHAT THIS CURVE CANNOT DO
-------------------------
The panel is 56 months, 18 of them summer. The two highest-utilisation months
are both summer with zero binding; the third and fourth — **2026-04 at 82.5%
and 2026-06 at 82.1%, both non-summer** — bound on every day and on half of
them. So the season dummy and the utilisation slope are no longer split off
four observations at the very top, as they were on 25 months: six summer
months now sit above 80% utilisation, with shares 0.000, 0.000, 0.000, 0.450,
0.524 and 0.864 between them.

That spread is the limitation in its new form. At essentially one utilisation
the summer share is anything at all, and the fitted shift is **-1.69
log-odds — 4.6 utilisation points at this slope**, against the -5.91 the
25-month panel recorded. Nearly three more years of data more than halved the
seasonal effect, so the mechanism survives and its magnitude does not: the
25-month reading was mostly the 2024 takeaway squeeze happening to fall
outside summer. A forecast leaning on summer months far above 86.4%
utilisation is leaning on a term that is both smaller and less sharply
identified than this module used to say.

The fit is a day-weighted linear regression of the log-odds of the observed
share on `[1, util, summer]`. A logit, not a probit or a GLM, because the
quantity being modelled is a *share of days* that must stay in (0, 1) under
extrapolation beyond the observed range, and because its coefficients read
directly as log-odds per point of utilisation. Day weighting is there because
the panel's months carry 17 to 23 prints; a 17-print month's share is a
weaker measurement and is not allowed to count the same.
"""
from __future__ import annotations

import datetime
import importlib.util
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

_PRICING_DIR = Path(__file__).resolve().parents[2]


def _load_sibling_component(name: str, path: Path):
    """Load another component's module by file path, under a private name.

    A bare `import fetch` would be ambiguous: `pricing/supply/fetch.py` and
    `pricing/net-storage/src/fetch.py` are different modules with the same
    name, and whichever lands on `sys.path` first wins for the whole process.
    Loading by path under a prefixed name means this component always gets
    the file it meant, and never shadows anyone else's import.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


capacity = _load_sibling_component(
    "congestion_capacity", _PRICING_DIR / "net_exports" / "src" / "capacity.py"
)
supply_fetch = _load_sibling_component(
    "congestion_supply_fetch", _PRICING_DIR / "supply" / "fetch.py"
)

#: Daily Waha prints, 2021-01 to 2026-11, from the Bloomberg NGTXOASI GNXF
#: drop. This replaced a 500-print oilpriceapi CSV covering 2024-10 to
#: 2026-10, and the replacement was checked rather than assumed: on the 500
#: days both series cover they disagree on the SIGN of the print on 13 days
#: of 500 (2.6%), and the monthly binding share -- the dependent variable of
#: this whole module -- is 0.362 against 0.348. They are the same
#: measurement. What the longer file buys is months: 56 that also have a
#: published balance, against 25.
#:
#: The headline negative-print share looks very different between the two
#: files (18% against 36%) and that difference is ENTIRELY the window: 2021
#: through 2023 ran almost no negative days, before PHP and Matterhorn and
#: before the 2024 takeaway squeeze. Comparing the two shares as published
#: would have condemned the better source.
WAHA_SPOT_XLSX = _PRICING_DIR.parent / "data" / "waha basis" / "NGTXOASI GNXF.xlsx"

#: The superseded source, kept addressable so the old panel can be
#: reproduced on demand -- `monthly_panel(csv=WAHA_SPOT_CSV)`.
WAHA_SPOT_CSV = (
    _PRICING_DIR
    / "net_exports"
    / "reference_capacity_balance"
    / "data"
    / "waha_oilpriceapi_2024_2026.csv"
)


def read_daily_prints(source: str | Path | None = None) -> pd.DataFrame:
    """Daily Waha prints as `date, waha_usd_mmbtu`, oldest first.

    Two shapes, because the sources have two shapes: the Bloomberg drop is
    an .xlsx with six header rows and PX_ASK/PX_BID/PX_LAST newest-first,
    and the superseded file is a two-column CSV. Reading both here means a
    caller comparing the panels is comparing panels and not parsers.
    """
    path = Path(WAHA_SPOT_XLSX if source is None else source)
    if path.suffix.lower() in (".xlsx", ".xls"):
        raw = pd.read_excel(path, header=6)
        if "PX_LAST" not in raw.columns:
            raise ValueError(
                f"{path.name} has no PX_LAST column; its header row moved. "
                f"Columns found: {list(raw.columns)}"
            )
        frame = raw.rename(columns={"Date": "date", "PX_LAST": "waha_usd_mmbtu"})
        frame = frame[["date", "waha_usd_mmbtu"]].dropna()
    else:
        frame = pd.read_csv(path)
    frame["date"] = pd.to_datetime(frame["date"])
    return frame.sort_values("date").reset_index(drop=True)

#: The STEO release the production leg of utilisation is read from. PINNED,
#: not resolved from today's date: letting it float would mean this curve —
#: and every test of it — silently refits whenever EIA publishes, so a green
#: suite would stop being evidence about the code. Re-pin deliberately, and
#: re-read the fit when you do.
STEO_RELEASE = "nov26"

#: The date the net_exports capacity survey was built, and so the date this
#: panel's capacity denominator is valid as of. `capacity.monthly` refuses to
#: serve a stale survey, and the earliest documented-but-unmodelled addition
#: (Blackcomb, 2.5 Bcf/d) comes due 2026-12 — so leaving `today` to resolve
#: from the calendar would turn this component red on 2026-12-01 for a reason
#: that has nothing to do with the congestion curve. Pinning it says plainly
#: that the panel is a historical reconstruction, measured against the
#: capacity series as it stood on this date.
CAPACITY_SURVEY_DATE = datetime.date(2026, 11, 21)

#: The window `panel_inputs` reads the observed balance over. Bounded below
#: by the first month STEO's archive carries the Permian breakout for, and
#: above by the last month net storage and field use have both reported --
#: 56 months, where the flat constant this replaced was defended on there
#: being only 25.
BALANCE_START = "2022-01"
BALANCE_END = "2026-08"

#: Months counted as summer. Chosen as the months when ERCOT and Desert
#: Southwest power burn pull gas out of the basin on the demand side of the
#: same pipes, which is the physical reason the same utilisation binds less;
#: it is also the window containing the panel's two zero-binding
#: highest-utilisation months. A dummy, not a harmonic, because 56 months is
#: four or five observations of each calendar month, which cannot identify a
#: smooth seasonal shape any better than 25 could.
SUMMER_MONTHS: tuple[int, ...] = (7, 8, 9, 10)

#: Minimum daily prints for a month to enter the panel. The spot series is
#: business-day and its first and last months are partial by construction, so
#: a month with a handful of prints carries a share measured on a handful of
#: days. Day weighting already discounts those months; this drops the ones
#: where the share is barely a measurement at all.
MIN_PRINTS_PER_MONTH = 10

#: The logit is undefined at 0 and 1, and 31 of the 56 months sit exactly
#: there — 28 with no negative day, three with nothing but. Clipping puts
#: them at ±6.9 log-odds, which is a stated choice with a stated consequence:
#: those months pull the slope less hard than an unbounded fit would let
#: them, so this curve is deliberately the flatter reading of the saturated
#: months rather than the steeper one.
SHARE_CLIP = 1e-3

#: Ceiling on `q`. A logit run past the top of its support goes to 1.0 fast
#: -- 0.990 at 95% utilisation and 0.998 at 100% -- and 1.0 is a claim of
#: CERTAINTY that this panel flatly contradicts. Five non-summer months sit
#: between 81.5% and 82.1% utilisation, essentially one level, and their
#: shares are 0.619, 0.895, 1.000, 1.000, 0.524. Utilisation plainly does not
#: determine the share even where the data IS, so asserting that it does
#: where the data is not would be inventing a measurement. (It was seven
#: months and 0.476/0.588/0.714/0.895/1.000/1.000/1.000 on the 25-month
#: panel, on a utilisation denominator that no longer exists; the point the
#: list is making is the one that survived, and the list itself is not.)
#:
#: The cost of not capping is paid downstream, not here. `dispersion` draws
#: the realised monthly share from a Beta whose variance is proportional to
#: q(1-q), so q = 1.0 draws a constant with ZERO spread. The live forecast
#: runs at 83-97% utilisation; off-summer the uncapped logit passes 0.95 at
#: 90.4% and reaches 0.990 by 95%, so it is saturated or nearly so
#: across the whole upper half of that band. The price fan would quietly
#: narrow to the residual bootstrap alone, in exactly the regime the model
#: exists to speak about.
#:
#: 0.98 rather than something nearer 1.0 because the Beta's width scales with
#: q(1-q): at 0.98 that is 0.0196, which is small but not nothing, and the
#: panel offers no evidence for a tighter ceiling. Only the top is clamped --
#: the lower end needs no floor, since the panel's zero-binding months are
#: real observations and q going to zero costs the fan nothing it has not
#: measured.
Q_MAX = 0.98


history = _load_sibling_component(
    "congestion_history", _PRICING_DIR / "balance_history.py"
)


def _as_monthly(series: pd.Series, name: str) -> pd.Series:
    """Put a caller's series on a monthly `PeriodIndex`.

    Three components publish these quantities on three different month
    conventions -- a `PeriodIndex`, a month-start `DatetimeIndex`, and the
    contract's `"YYYY-MM"` strings. Accepting all three and normalising here
    is the difference between a caller getting an answer and a caller
    getting a silently all-NaN column after `reindex`.
    """
    if not isinstance(series, pd.Series):
        raise TypeError(f"{name} must be a pandas Series, got {type(series)!r}")
    index = series.index
    if isinstance(index, pd.PeriodIndex):
        return series
    return pd.Series(
        series.to_numpy(),
        index=pd.PeriodIndex(pd.to_datetime(index.astype(str)), freq="M"),
        name=series.name,
    )


def panel_inputs(
    start: str = BALANCE_START,
    end: str = BALANCE_END,
    as_of: datetime.date | None = None,
) -> dict[str, pd.Series]:
    """`local_demand`, `field_use` and `net_storage`, Bcf/d, as published.

    A named loader rather than a default argument. The difference matters:
    a default hides which number went in, and the number that went in for
    the whole of this module's life was 1.8 flat. A call site now reads
    `monthly_panel(**panel_inputs())`, which says where the series came
    from, and anyone wanting a different vintage passes `as_of`.

    `local_demand` is PIPELINE deliveries only -- R/C/I plus power burn.
    `field_use` is the lease and plant fuel, measured wet at the wellhead
    and in the plant, which never reaches a pipeline: `monthly_panel` takes
    it off marketed production rather than counting it as demand.
    """
    balance = history.monthly_balance(start, end, as_of=as_of)
    months = pd.PeriodIndex(balance["month"], freq="M")
    return {
        "local_demand": pd.Series(
            balance["local_demand"].to_numpy(), index=months, name="local_demand"
        ),
        "field_use": pd.Series(
            balance["field_use"].to_numpy(), index=months, name="field_use"
        ),
        "net_storage": pd.Series(
            balance["net_storage"].to_numpy(), index=months, name="net_storage"
        ),
    }


def monthly_panel(
    csv: str | Path | None = None,
    release: str = STEO_RELEASE,
    today: datetime.date = CAPACITY_SURVEY_DATE,
    *,
    local_demand: pd.Series,
    field_use: pd.Series,
    net_storage: pd.Series,
) -> pd.DataFrame:
    """One row per month: utilisation, the binding share, and the day count.

    `share` is the fraction of that month's prints strictly below zero —
    strictly, because a $0.00 print is a market that cleared, not one that
    paid someone to take gas. `util` is the gas balance's own quantity,
    `(pipeline production - local demand - net storage) / takeaway
    capacity`, rebuilt here from the same components the balance uses rather
    than from a saved number, so the denominator of this regression and the
    denominator of the forecast cannot drift apart.

    `pipeline` production is `(marketed - field use) x DRY_FACTOR`: the
    lease and plant fuel burns at the wellhead and inside the processing
    plant, so it never reaches a pipeline and is not demand either. It comes
    off the marketed series BEFORE the shrink, which is the one ordering
    that keeps both terms on one basis -- subtracting the wet volume from
    the dry series would overstate the deduction by
    `field_use x (1 - DRY_FACTOR)`, and leaving it out altogether would
    understate it by `field_use x DRY_FACTOR`. `balance.py` derives the
    same arithmetic for the forward months.

    `local_demand`, `field_use` and `net_storage` are required, in Bcf/d, on
    a monthly index. They have NO default: a default is how this module came
    to carry a flat 1.8 Bcf/d for its whole life while the demand component
    published the real series, seasonal swing and all, every month.
    `panel_inputs()` returns all three from `pricing/balance_history.py` if
    that is what the caller wants.

    Columns: `month, util, share, price, days, summer, local_demand,
    field_use, net_storage`. `price` is carried for the layers above, which
    regress the level on this share; it plays no part in the fit here.
    """
    path = Path(WAHA_SPOT_XLSX if csv is None else csv)
    spot = read_daily_prints(path)
    spot["month"] = spot["date"].dt.to_period("M")

    by_month = spot.groupby("month")["waha_usd_mmbtu"]
    panel = pd.DataFrame(
        {
            "days": by_month.size(),
            "share": by_month.apply(lambda prints: float((prints < 0).mean())),
            "price": by_month.mean(),
        }
    )
    panel = panel[panel["days"] >= MIN_PRINTS_PER_MONTH]
    # The price series is longer than the published balance at both ends, so
    # the panel is the intersection. Trimming the ENDS is expected and is
    # recorded; a hole in the MIDDLE is a defect and raises below, because a
    # silently shorter regression is a different regression than the one
    # this curve is documented on.
    local_demand = _as_monthly(local_demand, "local_demand")
    field_use = _as_monthly(field_use, "field_use")
    net_storage = _as_monthly(net_storage, "net_storage")
    covered = (
        local_demand.dropna().index
        .intersection(field_use.dropna().index)
        .intersection(net_storage.dropna().index)
    )
    if len(covered) == 0:
        raise ValueError(
            "local_demand, field_use and net_storage share no month with a "
            "value, so there is no utilisation to take."
        )
    trimmed = [str(m) for m in panel.index if m < covered.min() or m > covered.max()]
    panel = panel[(panel.index >= covered.min()) & (panel.index <= covered.max())]
    if panel.empty:
        raise ValueError(
            f"{path.name} carries no month with at least "
            f"{MIN_PRINTS_PER_MONTH} prints, so there is no share to measure."
        )

    marketed = supply_fetch.steo_series(supply_fetch.MARKETED_GAS, release=release)
    takeaway = capacity.monthly(
        panel.index.min(), panel.index.max(), today=today
    )
    panel["local_demand"] = local_demand.reindex(panel.index)
    panel["field_use"] = field_use.reindex(panel.index)
    panel["net_storage"] = net_storage.reindex(panel.index)
    # The lease and plant fuel comes off MARKETED, before the shrink, so
    # both terms of the subtraction are on the basis they were measured on.
    pipeline = (
        marketed.reindex(panel.index) - panel["field_use"]
    ) * supply_fetch.DRY_FACTOR
    # The balance identity's own arithmetic: what has to leave the basin is
    # the gas that reaches a pipeline, less what is taken off it inside the
    # basin, less what goes into the ground. `balance.py` calls the same
    # quantity `implied_exports`.
    panel["util"] = (
        pipeline - panel["local_demand"] - panel["net_storage"]
    ) / takeaway.reindex(panel.index)

    missing = panel.index[panel["util"].isna()]
    if len(missing):
        raise ValueError(
            f"release {release!r}, the capacity series and the published "
            f"demand and storage series do not cover {len(missing)} panel "
            f"month(s): {', '.join(str(m) for m in missing)}. A missing "
            f"utilisation would drop those months from the regression "
            f"silently, which is a different panel than the one this curve "
            f"is documented on."
        )

    panel["summer"] = panel.index.month.isin(SUMMER_MONTHS)
    out = panel.reset_index()[
        [
            "month",
            "util",
            "share",
            "price",
            "days",
            "summer",
            "local_demand",
            "field_use",
            "net_storage",
        ]
    ]
    out.attrs["trimmed_to_balance"] = trimmed
    out.attrs["spot_source"] = Path(path).name
    return out


@dataclass(frozen=True)
class QFit:
    """The fitted congestion curve, in log-odds per unit of utilisation.

    `intercept` and `slope` are on the logit scale, so `slope` reads as the
    change in log-odds of a binding day per 1.0 of utilisation — currently
    **37.07**, i.e. roughly 0.37 log-odds per utilisation *point*, which is
    the steepness that makes the threshold a threshold rather than a ramp. It
    was 40.9 on the 25-month panel, so the curve is slightly flatter on real
    demand and storage inputs than the constants made it look.
    `summer_coef` is the seasonal shift in those same units: **-1.69**, which
    at this slope is 4.6 utilisation points, against -5.91 before.
    """

    intercept: float
    slope: float
    summer_coef: float
    pseudo_r2: float
    half_bind_util: float
    n: int

    def q(self, util: float, summer: bool) -> float:
        """The fraction of days expected to bind at `util` in this season.

        `summer` has no default on purpose. A default would make the
        seasonless call the easy one to write, and the seasonless call is
        exactly the error this module exists to prevent. On the shipped
        56-month fit, the seasonless curve prices 2026-07 and 2026-08 — the
        panel's two highest-utilisation months, both of which printed no
        negative day at all — at -$0.22 and -$1.02 against the +$1.75 and
        +$2.00 realised. Stating the season is one word.

        The -$2.41-where-+$1.97-realised figure this docstring used to quote
        is the 25-month panel's version of the same error and is kept in
        `backtest.py` as history; the 74-points-of-coverage figure beside it
        was never this error's at all — 4/25 = 16% was the independent-day
        fan, which is `dispersion`'s failure and not this one's.

        The result is capped at `Q_MAX`, and only at the top. See that
        constant: an uncapped q reaches 0.990 by 95% utilisation and 0.998 by
        100%, which is a claim of certainty this panel contradicts at the one
        level where it can be checked, and which collapses the downstream fan
        to nothing. Off-summer the cap starts binding at 93.0% utilisation.
        """
        z = (
            self.intercept
            + self.slope * float(util)
            + self.summer_coef * float(bool(summer))
        )
        # The logistic, written in the branch that cannot overflow: at the
        # utilisations this curve is extrapolated to, `exp(-z)` is large
        # enough to raise rather than saturate.
        if z >= 0.0:
            value = 1.0 / (1.0 + math.exp(-z))
        else:
            odds = math.exp(z)
            value = odds / (1.0 + odds)
        return min(value, Q_MAX)


def fit(panel: pd.DataFrame) -> QFit:
    """Day-weighted logit regression of the binding share on utilisation.

    Weights are the day counts, so a 23-print month counts a third again as
    much as a 17-print one; shares are clipped to `SHARE_CLIP` before the
    log-odds are taken, because **55% of the panel — 31 of 56 months — sits
    exactly at 0 or 1** (see that constant for what the clip costs). On the
    25 months this module was first written against it was a third, so the
    clip now binds on more than half the observations rather than a minority
    of them, and the flatter reading it buys is correspondingly more of a
    choice.

    `pseudo_r2` is the day-weighted R² **on the logit scale**, which is the
    scale the regression actually minimises on — currently **0.282**. It is
    not the number to quote for how well the curve tracks the data, and on
    this panel it is the FLATTERING one: day-weighted on the share scale the
    same fit explains **0.218** (0.234 unweighted), where on the 25-month
    panel the share-scale figure was 0.52 and the comparison ran the other
    way. Both are reported rather than picking whichever is higher; the
    logit-scale figure is the one that would move if the fit itself changed.
    """
    required = {"share", "util", "summer", "days"}
    missing = required - set(panel.columns)
    if missing:
        raise ValueError(
            f"panel is missing column(s) {sorted(missing)}; it should come "
            f"from `monthly_panel()`."
        )

    share = panel["share"].to_numpy(float).clip(SHARE_CLIP, 1.0 - SHARE_CLIP)
    log_odds = np.log(share / (1.0 - share))
    design = np.column_stack(
        [
            np.ones(len(panel)),
            panel["util"].to_numpy(float),
            panel["summer"].to_numpy(float),
        ]
    )
    weights = panel["days"].to_numpy(float)
    if len(panel) <= design.shape[1]:
        raise ValueError(
            f"{len(panel)} month(s) cannot identify {design.shape[1]} "
            f"coefficients; this curve needs a panel, not a handful of "
            f"months."
        )

    root_w = np.sqrt(weights)
    beta, *_ = np.linalg.lstsq(design * root_w[:, None], log_odds * root_w, rcond=None)
    intercept, slope, summer_coef = (float(b) for b in beta)

    if slope <= 0.0:
        raise ValueError(
            f"fitted utilisation slope is {slope:.3f}, i.e. congestion "
            f"falling as the pipes fill. That is not a flat curve, it is a "
            f"sign error or a broken denominator upstream -- and it would "
            f"make `half_bind_util` meaningless rather than merely wrong."
        )

    residual = log_odds - design @ beta
    mean = np.average(log_odds, weights=weights)
    pseudo_r2 = 1.0 - float(
        np.sum(weights * residual**2) / np.sum(weights * (log_odds - mean) ** 2)
    )

    return QFit(
        intercept=intercept,
        slope=slope,
        summer_coef=summer_coef,
        pseudo_r2=pseudo_r2,
        # q = 0.5 is log-odds 0, so the threshold is where the non-summer
        # line crosses zero -- 82.5% on this panel. Quoted off-summer because
        # that is the regime the threshold is a threshold in, but no longer
        # because summer's crossing is unreachable: on 56 months it sits at
        # 87.1%, which is inside the 83-97% band the live forecast runs, so
        # the summer branch now has a threshold too and a caller reading this
        # field as "the" threshold is reading the off-summer one only.
        half_bind_util=-intercept / slope,
        n=len(panel),
    )

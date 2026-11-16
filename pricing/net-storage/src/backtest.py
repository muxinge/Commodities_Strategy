"""Rolling-origin backtest of the intrinsic net-storage schedule.

At each month-end origin: take the Waha strip knowable on that date, anchor
the LP on the freshest G-3 report *published* by then, solve, and record
what the schedule said about each of the next six delivery months against
what Permian working gas actually did. The scored quantity is the monthly
*change* in working gas, in Bcf, which is what `benchmarks` scores, so the
model and the three null models read off the same axis.

**Everything here exists to be point-in-time, and there are two channels
for getting that wrong:**

1. *The curve.* A quote dated after the origin. `curve.strip_as_of` owns
   this; every output row carries `quote_date` (its own target month's
   quote) and `strip_quote_date` (the latest quote anywhere in the solved
   strip) so the guarantee is assertable on the output rather than
   inferred from the construction.
2. *The inventory.* A G-3 report *published* after the origin. The reports
   lag their nominal month by one to four months and the lag varies, so
   "the report for month X" is not knowable at the end of month X.
   `benchmarks.latest_observation` owns that rule; every row carries
   `report_published_at`, the publication timestamp of the report the
   starting inventory came from.

The asset is the one `forecast.build` assembles -- observed rate caps,
estimated ratchets, an inventory envelope from the observed extremes --
but built from *published* inventory only. The live path uses the whole
series for those, which is correct live and look-ahead here.

Baselines are recomputed on the model's own origins. The published
benchmark figures (zero 2.836, persistence 4.113, seasonal 2.467 Bcf MAE)
were scored over 64 origins from 2021-04 on the combined Texas + New
Mexico footprint; the Waha basis leg only reaches back about a year per
contract, so the model cannot be scored before mid-2024. Comparing a
thin-sample model MAE against those figures would be meaningless on both
counts, so `score` returns `zero_bcf`, `persistence_bcf` and
`seasonal_bcf` alongside `model_bcf`, all from `benchmarks.score_benchmarks`
itself rather than from new baseline maths of our own.

**Footprint.** This scores the whole Permian storage footprint, Texas
*and* New Mexico -- 73.4 Bcf of working capacity, of which New Mexico is
81% -- which is what the live path ships and what the published benchmarks
were scored on. A Texas-only backtest would validate 19% of the asset and
could not carry a ship/no-ship decision. New Mexico arrives as `extra`,
the EIA statewide series, and `score` resolves it from the same fixture
`forecast.build` reads unless the caller passes its own; `extra=None` is
an explicit opt-out to Texas only, not something that can happen by
forgetting an argument.

The EIA publishes no vintage dates for that series, so its availability is
an assumption (`benchmarks.assumed_publication`, a two-month lag) rather
than an observation, and it is the *binding* one: the anchor is the latest
month both sources had published, which costs one to two months of anchor
freshness against Texas alone. With New Mexico at 81% of the asset the
level being right beats the level being fresh.
"""
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

import benchmarks
import curve
from benchmarks import (
    PERMIAN_TX,
    aggregate_inventory,
    assumed_publication,
    latest_observation,
    score_benchmarks,
)
from curve import BLOOMBERG_DROP, strip_as_of
from eia import parse_state_series
from ratchets import estimate_ratchets, observed_rate_caps
from solve import Asset, solve_schedule

#: The three folders of the manually-dropped Bloomberg exports that hold
#: distinct contracts. `Waha_basis_BDH_files` is deliberately absent: it
#: duplicates `waha basis`, and loading both would double every basis
#: print.
DROP_DIRECTORIES = ("Re__blmbg_waha", "Re__blmbg_waha 1", "waha basis")

HORIZONS = range(1, 7)

#: The EIA New Mexico export `forecast.build` reads on the live path.
NEW_MEXICO_HTML = Path(__file__).parent.parent / "tests" / "fixtures" / "eia-new-mexico.html"

#: `score(extra=...)`'s default: resolve New Mexico rather than silently
#: scoring 19% of the asset. `extra=None` opts out explicitly.
DEFAULT_EXTRA = "new-mexico"


@lru_cache(maxsize=4)
def new_mexico(path=NEW_MEXICO_HTML):
    """The EIA statewide New Mexico working-gas series, in Bcf."""
    return parse_state_series(Path(path).read_text())

#: Why an origin was not scored. Counted, never silent.
SKIP_REASONS = (
    "thin_strip",            # strip_as_of raised: fewer than two months qualify
    "short_strip",           # fewer delivery months than horizons asked for
    "strip_not_contiguous",  # a hole, or it does not start at origin_month + 1
    "no_report",             # no G-3 report published by this origin at all
    "published_gap",         # a late report was overtaken: a hole in what is visible
    "no_history",            # not enough published inventory to shape the asset
    "no_actual",             # no target month has a realized change yet
    "no_baseline",           # benchmarks declined this origin (its 24-month floor)
    "infeasible",            # the LP did not solve
)

COLUMNS = (
    "origin",
    "origin_month",
    "horizon",
    "target_month",
    "actual_bcf",
    "model_bcf",
    "zero_bcf",
    "persistence_bcf",
    "seasonal_bcf",
    "quote_date",
    "strip_quote_date",
    "report_published_at",
    "anchor_month",
    "anchor_observed_on",
    "anchor_source",
    "inv_start_bcf",
    "last_known_month",
    "stale_months",
)
_PERIOD_COLUMNS = ("origin_month", "target_month", "anchor_month", "last_known_month")


class OriginInputs:
    """Per-origin solver inputs, so a row's `model_bcf` can be re-solved.

    Compared by identity on purpose: pandas compares `DataFrame.attrs`
    dicts when it merges or concatenates, and a DataFrame sitting in attrs
    turns that comparison into "the truth value of a DataFrame is
    ambiguous". Identity equality keeps `scored.merge(other)` working,
    which is exactly what the look-ahead tests do.
    """

    __slots__ = ("assets", "ratchets", "strips")

    def __init__(self):
        self.assets, self.ratchets, self.strips = {}, {}, {}

    def record(self, origin_month, asset, ratchets, strip):
        self.assets[origin_month] = asset
        self.ratchets[origin_month] = ratchets
        self.strips[origin_month] = strip

    def __eq__(self, other):
        return self is other

    def __hash__(self):
        return id(self)


# --- The Bloomberg drop --------------------------------------------------


def load_backtest_curve(directories=DROP_DIRECTORIES, root=BLOOMBERG_DROP,
                        on_defect="drop_prints"):
    """The historical curve panel, loaded contract by contract.

    `curve.load_curve` refuses a whole directory when any Waha basis print
    is positive, which is the right call for the live path -- a positive
    Waha basis is a genuine data defect, and today's drop has one:
    `BWAHM J26`'s final two prints (2026-03-30 and -31) flip sign with the
    magnitude preserved, after 258 correctly-signed negative prints.

    That single defect cannot be allowed to decide the backtest by
    accident. Excluding the contract removes the 2026-04 delivery month
    from every strip, which costs six origins out of about twenty -- so
    both readings are available and neither is silent:

    * `drop_prints` (default) treats a sign-flipped print as a defective
      non-quote and drops it, exactly as `strip_as_of` already treats a
      print with no `last` price as "not a quote" and falls back to the
      most recent real one. The contract, and the delivery month, survive.
      If *every* print of a contract is defective this raises instead,
      because dropping them all would delete the delivery month in
      silence.
    * `exclude_contract` drops the whole contract, and with it the
      delivery month.

    Either way the defect is recorded on `frame.attrs["defects"]`, so a run
    that silently depended on it is not possible.
    """
    if on_defect not in ("drop_prints", "exclude_contract"):
        raise ValueError(f"unknown on_defect {on_defect!r}")
    frames, defects = [], []
    for directory in directories:
        paths = sorted((Path(root) / directory).glob("*.xlsx"))
        if not paths:
            raise ValueError(f"no .xlsx exports in {Path(root) / directory}")
        for path in paths:
            series = curve._read(path)
            series["stale"] = series.last.diff().fillna(1) == 0
            # The same rule curve.load_curve raises on; see its
            # positive-basis check, which is the authority for it.
            defective = (series.leg == "waha_basis") & (series.last > 0)
            if not defective.any():
                frames.append(series)
                continue
            record = dict(
                file=path.name,
                security=series.security.iloc[0],
                delivery_month=series.delivery_month.iloc[0],
                prints_dropped=int(defective.sum()),
                prints_total=len(series),
                dates=[d.strftime("%Y-%m-%d") for d in sorted(series.as_of[defective])],
                action=on_defect,
            )
            if on_defect == "drop_prints":
                if defective.all():
                    raise ValueError(
                        f"{path}: every print of {record['security']} has a "
                        f"positive Waha basis; dropping them would delete "
                        f"delivery month {record['delivery_month']} silently"
                    )
                defects.append(record)
                frames.append(series[~defective])
            else:
                defects.append(record)
    tidy = pd.concat(frames, ignore_index=True)
    tidy = tidy.sort_values(["leg", "delivery_month", "as_of"]).reset_index(drop=True)
    tidy.attrs["defects"] = defects
    return tidy


# --- The rolling loop ----------------------------------------------------


def _origin_dates(tidy):
    """Month-end dates spanned by the curve panel.

    Month-end, per the ruling: a mid-month origin would mix a
    partially-elapsed delivery month into the strip. Bounded above by the
    last quote, so an origin never post-dates the data it is supposed to
    be standing in.
    """
    return pd.date_range(tidy.as_of.min(), tidy.as_of.max(), freq="ME")


def _baselines(history, fields, horizons, extra):
    """`benchmarks`' own null-model forecasts, keyed to this loop's origins.

    A month-end origin at the end of month M is the same knowledge instant
    as `score_benchmarks`' origin *period* M + 1 (whose as-of is the first
    instant of M + 1), and this loop's horizon h targets M + h, which is
    that origin plus h - 1. So benchmark horizon 0 is this loop's horizon
    1, and `score_benchmarks` is asked for shifted horizons rather than
    having its point-in-time filtering, its seasonal median, its
    publication-lag handling or its 24-month floor re-implemented here.
    """
    shifted = range(min(horizons) - 1, max(horizons))
    scored = score_benchmarks(history, fields=fields, horizons=shifted, extra=extra)
    by_pair = {
        (row.origin, row.horizon): row for row in scored.itertuples(index=False)
    }
    # stale_months is constant within an origin: it is the distance from the
    # origin to the last change month published by then.
    frontier = {
        origin: origin - int(group.stale_months.iloc[0])
        for origin, group in scored.groupby("origin")
    }
    return by_pair, frontier


def _published_inventory(visible, extra, origin):
    """Working gas in Bcf per month, from what had published by `origin`.

    The same arithmetic as `benchmarks.aggregate_inventory` -- Texas rows
    summed, then the `extra` series added on the shared months -- applied
    to rows already filtered to `published_at <= origin`, which is what
    makes it point-in-time by construction rather than by a later
    subtraction. `extra` carries no vintage of its own, so its months are
    filtered by `assumed_publication`, the same convention
    `score_benchmarks` holds the combined series back by.

    A month only partly published would read low here; in this history
    every facility in a month shares one report and one publication
    timestamp, so that does not arise.
    """
    texas = visible.groupby("month").working_gas_mmcf.sum(min_count=1) / 1000
    if extra is None:
        return texas
    assumed = assumed_publication(extra.index)
    shared = texas.index.intersection(assumed.index[assumed <= origin])
    return (texas[shared] + extra[shared]).rename("working_gas_bcf")


def _asset(published, inv_start, caps):
    """The asset `forecast.build` assembles, from published inventory only.

    The envelope is widened to contain `inv_start` when it has to be. The
    live path never needs that -- it takes the extremes from a series that
    already includes its own starting point -- but point-in-time the
    observed extremes lag the anchor by two to four months, and a fresh
    anchor outside a stale envelope makes the LP infeasible at month one.
    Widening keeps the observation; clamping the anchor would discard it.
    """
    floor = min(float(published.min()), inv_start)
    return Asset(
        inv_start=inv_start,
        inv_min=floor,
        inv_max=max(float(published.max()), inv_start),
        inv_target=floor,
        peak_inject_bcf_d=caps["inject"],
        peak_withdraw_bcf_d=caps["withdraw"],
    )


def score(history, tidy, fields=PERMIAN_TX, horizons=HORIZONS, extra=DEFAULT_EXTRA,
          use_preliminary=True):
    """Rolling-origin scores for the intrinsic schedule, in Bcf per month.

    One row per (origin, horizon): the realized change in working gas, the
    schedule's `s_net` for that delivery month, and what each null model
    would have said -- all from information available at the origin.

    `extra` defaults to the New Mexico series the live path reads, so the
    scored footprint is the whole 73.4 Bcf asset; pass `extra=None` to
    score Texas alone, which is 19% of it.

    An origin is skipped, and counted on `frame.attrs["skipped"]`, when its
    strip raises, is shorter than the horizons asked for, or does not run
    contiguously from `origin_month + 1`; when no report had been published
    by then; when no target month has realized yet; or when the LP does not
    solve. Per the ruling, a skipped origin is never backfilled with a
    shorter strip or a previous day's quotes.
    """
    horizons = sorted(int(h) for h in horizons)
    if horizons != list(range(1, len(horizons) + 1)):
        raise ValueError(f"horizons must be 1..n, got {horizons}")
    months = max(horizons)
    extra = new_mexico() if isinstance(extra, str) and extra == DEFAULT_EXTRA else extra

    inventory = aggregate_inventory(history, fields, extra=extra)
    change = inventory.diff().dropna()
    prepared = benchmarks._prepare(history, fields)
    baseline, frontier = _baselines(history, fields, horizons, extra)

    rows, skipped, inputs = [], Counter(), OriginInputs()
    origin_dates = _origin_dates(tidy)
    for origin_date in origin_dates:
        origin_month = origin_date.to_period("M")
        # The last instant of the origin month, and the single knowledge
        # cutoff used everywhere below: quotes, reports and inventory are
        # all filtered with `<= cutoff`.
        cutoff = origin_month.to_timestamp(how="end")
        origin = cutoff.tz_localize("UTC")

        try:
            strip = strip_as_of(tidy, cutoff, months=months)
        except ValueError:
            skipped["thin_strip"] += 1
            continue
        if len(strip) < months:
            skipped["short_strip"] += 1
            continue
        if list(strip.delivery_month) != [origin_month + h for h in horizons]:
            skipped["strip_not_contiguous"] += 1
            continue

        visible = prepared[prepared.published_at <= origin]
        if visible.empty:
            skipped["no_report"] += 1
            continue
        # `latest_observation` is the authority on which report an origin
        # may see -- and, with `extra`, on which month *both* sources had
        # published. Asking it without the preliminary names that report's
        # own month, which the mid-month reading hides behind month + 1.
        try:
            anchor_month = latest_observation(
                history, fields, origin, use_preliminary=False, extra=extra
            )["month"]
        except ValueError:
            skipped["no_report"] += 1
            continue
        # Taken over *every* row for the anchor month, not only the ones
        # visible at the origin. A safe-looking timestamp re-derived from
        # the visible rows would stay <= origin even if the anchor itself
        # came from a future report, which is the self-consistent version
        # of the leak and the one worth catching: this way a bad anchor
        # lands on the output row as a future publication date. With
        # `extra` the slower of the two sources is what made the anchor
        # knowable, so that is the date carried.
        report_published_at = prepared[prepared.month == anchor_month].published_at.max()
        if extra is not None:
            report_published_at = max(
                report_published_at, assumed_publication([anchor_month]).iloc[0]
            )
        published = _published_inventory(visible, extra, origin)
        if published.index.max() != anchor_month:
            raise ValueError(
                f"{origin_month}: the freshest published month ({published.index.max()}) "
                f"disagrees with latest_observation's anchor ({anchor_month}); one of "
                f"them is reading a partially published report"
            )
        # The lag varies from one to four months, so a late report can be
        # overtaken and leave a hole. The caps and the ratchet envelope
        # come from this series' month-on-month differences, and across a
        # hole a difference would silently span two months.
        span = int((published.index.max() - published.index.min()).n) + 1
        if len(published) != span:
            skipped["published_gap"] += 1
            continue

        targets = [(h, origin_month + h) for h in horizons if origin_month + h in change.index]
        if not targets:
            skipped["no_actual"] += 1
            continue
        pairs = [(h, baseline.get((origin_month + 1, h - 1))) for h, _ in targets]
        if any(row is None for _, row in pairs):
            skipped["no_baseline"] += 1
            continue

        observation = latest_observation(
            history, fields, origin, use_preliminary=use_preliminary, extra=extra
        )
        inv_start = float(observation["level_bcf"])
        # The reports lag by one to four months, so even the mid-month
        # preliminary reading -- the freshest thing an origin can have --
        # falls inside the origin month. Anything later is a leak.
        if observation["observed_on"] > origin:
            raise ValueError(
                f"{origin_month}: inventory anchor observed on "
                f"{observation['observed_on']}, after the origin"
            )
        caps = observed_rate_caps(published)
        try:
            envelope = estimate_ratchets(
                published,
                peak_inject_bcf_d=caps["inject"],
                peak_withdraw_bcf_d=caps["withdraw"],
            )
        except ValueError:
            skipped["no_history"] += 1
            continue
        asset = _asset(published, inv_start, caps)
        try:
            schedule = solve_schedule(
                strip.set_index("delivery_month")["waha"], asset, ratchets=envelope
            )
        except RuntimeError:
            skipped["infeasible"] += 1
            continue

        quote_date = dict(
            zip(strip.delivery_month, strip.quote_date.dt.tz_localize("UTC"))
        )
        strip_quote_date = max(quote_date.values())
        inputs.record(origin_month, asset, envelope, strip)
        for (horizon, target), (_, null) in zip(targets, pairs):
            actual = float(change[target])
            if actual != float(null.actual):
                raise ValueError(
                    f"{origin_month}+{horizon}: realized change disagrees with "
                    f"benchmarks ({actual} vs {null.actual}) for {target}"
                )
            rows.append(
                dict(
                    origin=origin,
                    origin_month=origin_month,
                    horizon=horizon,
                    target_month=target,
                    actual_bcf=actual,
                    model_bcf=float(schedule.s_net[target]),
                    zero_bcf=float(null.zero),
                    persistence_bcf=float(null.persistence),
                    seasonal_bcf=float(null.seasonal),
                    quote_date=quote_date[target],
                    strip_quote_date=strip_quote_date,
                    report_published_at=report_published_at,
                    anchor_month=anchor_month,
                    anchor_observed_on=observation["observed_on"],
                    anchor_source=observation["source"],
                    inv_start_bcf=inv_start,
                    last_known_month=frontier[origin_month + 1],
                    stale_months=int((origin_month - anchor_month).n),
                )
            )

    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    if len(frame):
        for column in _PERIOD_COLUMNS:
            frame[column] = pd.PeriodIndex(frame[column], freq="M")
        frame["horizon"] = frame.horizon.astype(int)
    unlisted = set(skipped) - set(SKIP_REASONS)
    if unlisted:
        raise ValueError(f"skip reason(s) missing from SKIP_REASONS: {sorted(unlisted)}")
    frame.attrs["skipped"] = {
        reason: skipped[reason] for reason in SKIP_REASONS if skipped.get(reason)
    }
    frame.attrs["origins_considered"] = len(origin_dates)
    frame.attrs["origins_scored"] = int(frame.origin.nunique()) if len(frame) else 0
    frame.attrs["fields"] = tuple(fields)
    frame.attrs["footprint"] = "texas" if extra is None else "texas+extra"
    frame.attrs["inputs"] = inputs
    # Plain scalars and lists only, so attrs stays comparable -- see
    # OriginInputs for why that matters.
    frame.attrs["defects"] = list(tidy.attrs.get("defects", []))
    return frame


def scorecard(scored, models=("model", "zero", "persistence", "seasonal")):
    """MAE in Bcf per model, overall and by horizon.

    Delegates to `benchmarks.scorecard` on renamed columns, so the model's
    scorecard and the published benchmark scorecard are the same object
    computed the same way and read the same.
    """
    renamed = {f"{model}_bcf": model for model in models}
    renamed["actual_bcf"] = "actual"
    return benchmarks.scorecard(scored.rename(columns=renamed), models=models)


def level_rmse(scored, history, models=("model", "zero", "persistence", "seasonal")):
    """RMSE in Bcf of the compounded inventory LEVEL, over the horizon.

    `scorecard`'s MAE scores one month's change at a time, so an origin
    whose horizon-1..5 errors happen to cancel and horizon-6 does not
    looks identical, by that metric, to one whose errors are independent
    noise of the same size -- a storage model's errors compound, and
    change MAE alone cannot see it.

    For each origin, each model's own monthly change forecasts
    (`model_bcf`, `zero_bcf`, `persistence_bcf`, `seasonal_bcf`) are
    cumulated in horizon order from that origin's own `inv_start_bcf`
    anchor, giving an implied inventory level at every target month. That
    is compared against the actual inventory at the target month -- today's
    revised figure, read back from `benchmarks.aggregate_inventory` on the
    same `fields`/footprint `score()` recorded in `scored.attrs`, not a
    second copy of the aggregation arithmetic.
    """
    if not len(scored):
        raise ValueError("level_rmse: no scored rows to measure")
    fields = scored.attrs.get("fields")
    footprint = scored.attrs.get("footprint")
    if not fields or footprint not in ("texas", "texas+extra"):
        raise ValueError(
            "level_rmse: scored frame is missing score()'s fields/footprint attrs"
        )
    extra = new_mexico() if footprint == "texas+extra" else None
    inventory = benchmarks.aggregate_inventory(history, list(fields), extra=extra)

    frame = scored.sort_values(["origin", "horizon"]).reset_index(drop=True)
    actual_level = inventory.reindex(frame.target_month).to_numpy()
    start = frame.inv_start_bcf.to_numpy()
    horizon = frame.horizon.to_numpy()

    squared_error = {}
    for model in models:
        predicted = start + frame.groupby("origin")[f"{model}_bcf"].cumsum().to_numpy()
        squared_error[model] = (predicted - actual_level) ** 2

    def rmse(mask):
        return {
            model: float(np.sqrt(err[mask].mean())) for model, err in squared_error.items()
        }

    return dict(
        observations=len(frame),
        origins=int(frame.origin.nunique()),
        overall=rmse(slice(None)),
        by_horizon={int(h): rmse(horizon == h) for h in sorted(set(horizon))},
    )

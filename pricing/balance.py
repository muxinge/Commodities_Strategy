"""Assemble the component forecasts into the Waha balance.

The identity is

    pipeline supply = local demand + net exports + net storage

with net storage positive for injection, so storage behaves as demand.
Every component writes a contract-conforming CSV (see ``contract.py``);
``assemble`` reads them, checks they describe the same horizon, and lays
them out one row per period per scenario with a column per component.

**Every term is pipeline gas.** Lease fuel is burned at the wellhead and
plant fuel inside the processing plant, so neither is ever pipeline gas and
neither belongs in this identity -- not as supply, and not as demand. EIA's
own accounting carries field use as a demand component against dry
production, which is self-consistent but describes a different quantity and
mixes bases: every ``FieldUse`` input is a WET wellhead measurement (RRC
disposition-code-1 lease fuel, RRC county gas production, OCD Eddy+Lea
produced gas) with no conversion anywhere, while ``Supply`` is already
``marketed x DRY_FACTOR``.

So field use is deducted from marketed production *before* the shrink:

    pipeline_supply = (marketed - FieldUse) x DRY_FACTOR
                    = Supply - FieldUse x DRY_FACTOR

The deduction MOVES to the other side of the shrink; it does not go away.
Deleting ``FieldUse`` from the demand side and leaving ``Supply`` alone is
the tempting wrong implementation -- it keeps gas that is burned before the
plant ever sees it, and on the committed 2026-12 figures it overstates
egress by ``FieldUse x DRY_FACTOR`` = 0.900 Bcf/d. Done correctly the whole
effect on egress is ``FieldUse x (1 - DRY_FACTOR)`` = +0.279 Bcf/d, which is
only the fuel that would have shrunk away in processing regardless.

``FieldUse`` is still published as a column, beside the shrunk
``field_use_dry`` that is actually subtracted, because it is a number worth
reading. It is simply not demand.

``implied_exports`` is reported but is **not** an input: nobody here
forecasts exports. It is the residual the identity leaves, published so it
can be compared with the exports member's own number. A large residual
means one of the components is wrong, not that exports are known.

``cross_check`` compares the bottom-up PowerBurn forecast against EIA's
``n3045`` deliveries-to-electric-power series, which no component uses.
It is the only outside check the power model has.
"""
from __future__ import annotations

import argparse
import importlib.util
from functools import lru_cache
from pathlib import Path

import pandas as pd

from contract import ContractError, validate

PRICING_DIR = Path(__file__).resolve().parent

# Pipeline deliveries inside the basin -- gas that reached a pipeline and was
# taken off it by a consumer. Supply and NetStorage are the two sides of the
# identity and are not part of this sum, and neither is FieldUse: see the
# module docstring and SUPPLY_DEDUCTIONS.
DEMAND_COMPONENTS: tuple[str, ...] = (
    "Residential",
    "Commercial",
    "Industrial",
    "PowerBurn",
)

#: Components measured WET at the wellhead or in the plant, burned before the
#: gas is pipeline gas. They come off marketed production before the
#: marketed-to-dry shrink, so what the balance subtracts is the component
#: times ``DRY_FACTOR``, not the component.
SUPPLY_DEDUCTIONS: tuple[str, ...] = ("FieldUse",)

REQUIRED_COMPONENTS: tuple[str, ...] = (
    "Supply", *DEMAND_COMPONENTS, *SUPPLY_DEDUCTIONS, "NetStorage",
)

# How far PowerBurn may sit from the independent EIA series before it is
# called a disagreement, as a fraction of the EIA value.
CROSS_CHECK_TOLERANCE = 0.25


@lru_cache(maxsize=1)
def dry_factor() -> float:
    """``pricing/supply``'s marketed-to-dry shrink, read from that module.

    Loaded BY PATH under a private name rather than imported: two components
    ship a ``fetch.py``, so a bare ``import fetch`` resolves to whichever
    landed on ``sys.path`` first -- the collision ``balance_history.py``
    documents from the other direction. Read rather than copied because a
    second literal 0.763 is a second thing to edit and a chance to disagree;
    the value itself is an open decision and belongs to one module.
    """
    path = PRICING_DIR / "supply" / "fetch.py"
    spec = importlib.util.spec_from_file_location("balance_supply_fetch", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load the supply component from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return float(module.DRY_FACTOR)


def resolve_components(
    directory: Path | str,
    *,
    wanted: tuple[str, ...] = REQUIRED_COMPONENTS,
    prefer: tuple[str, ...] = (),
) -> dict[str, Path]:
    """Map each wanted component to the one contract file in `directory` that carries it.

    Read the contract, not the filename. Every contract row states its own
    ``component``, so which file a component sits in is an implementation
    detail of whoever wrote the directory -- and consumers that hard-coded a
    filename per component broke on a layout that held everything they needed.
    ``pricing/runs/`` packs four demand components into ``demand.csv``, and
    ``net_exports/src/forecast.py`` demanded ``Residential.csv``,
    ``FieldUse.csv`` and five more siblings that have never existed there.

    Files without a ``component`` column are skipped rather than read: the same
    directory holds ``balance.csv``, which is this module's OUTPUT and has a
    column per component instead. Globbing ``*.csv`` without that check feeds
    the balance its own output.

    A component carried by more than one file raises instead of guessing.
    ``pricing/runs/`` holds ``power.csv``, ``power_observed.csv`` and
    ``power_raw.csv``, all three carrying ``PowerBurn``, and the choice between
    them is a modelling decision: ``waha_netback`` wants the observed
    calibration because it is anchored on EIA-923's measured burn, which is
    what ``balance_history.py`` replays. Pass `prefer` -- filenames, in
    priority order -- to state that choice.

    Returns ``{component: path}`` with exactly one path per component, so
    ``assemble``'s double-count guard still has one file per component to hold.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise ContractError(f"{directory} is not a directory")

    carriers: dict[str, list[Path]] = {}
    for path in sorted(directory.glob("*.csv")):
        try:
            columns = pd.read_csv(path, nrows=0).columns
        except Exception:
            continue
        if "component" not in columns:
            continue
        for name in pd.read_csv(path, usecols=["component"])["component"].unique():
            carriers.setdefault(str(name), []).append(path)

    resolved: dict[str, Path] = {}
    ambiguous: list[str] = []
    for name in wanted:
        candidates = carriers.get(name, [])
        if len(candidates) == 1:
            resolved[name] = candidates[0]
        elif len(candidates) > 1:
            chosen = [p for stem in prefer for p in candidates if p.name == stem]
            if chosen:
                resolved[name] = chosen[0]
            else:
                ambiguous.append(
                    f"{name} is carried by "
                    + " and ".join(p.name for p in candidates)
                )

    missing = [name for name in wanted if name not in resolved
               and name not in {a.split(" is carried")[0] for a in ambiguous}]
    if missing:
        raise ContractError(
            f"no file in {directory} carries component(s) {', '.join(missing)}. "
            f"Run those components first; this reads their published contract "
            f"output and has no view of its own. Files present: "
            f"{', '.join(sorted(p.name for p in directory.glob('*.csv'))) or 'none'}."
        )
    if ambiguous:
        raise ContractError(
            "; ".join(ambiguous)
            + ". The balance sums its pivot, so choosing for you could "
            "double-count or silently swap a calibration. Pass `prefer` with "
            "the filename you mean."
        )
    return resolved


def assemble(paths: list[Path]) -> pd.DataFrame:
    """Read component contract CSVs into one balance frame.

    Returns one row per (period, period_type, scenario) with a column per
    component, plus ``field_use_dry``, ``pipeline_supply``, ``local_demand``
    and ``implied_exports``. Consumers that close the balance identity want
    ``pipeline_supply``, not ``Supply``: the latter still carries the lease
    and plant fuel that never reaches a pipeline. Raises
    ContractError if any file violates the contract, if a required
    component is absent, or if the components do not describe the same set
    of periods -- summing forecasts made for different horizons would be
    arithmetic without meaning.
    """
    frames = []
    for path in paths:
        frame = pd.read_csv(path)
        validate(frame, Path(path).stem)
        frames.append(frame)

    combined = pd.concat(frames, ignore_index=True)

    # A component may only arrive once. Power writes one file per
    # calibration and both carry PowerBurn, so handing in both would sum
    # them into a plausible-looking number at roughly double. The pivot
    # below aggregates with sum, which is what makes this silent.
    sources = {}
    for path, frame in zip(paths, frames):
        for name in frame["component"].unique():
            if name in sources:
                raise ContractError(
                    f"{name} appears in two files: {Path(sources[name]).name} and "
                    f"{Path(path).name}. The balance sums its pivot, so this would "
                    f"double-count {name}. Pass exactly one file per component."
                )
            sources[name] = path

    # Horizon first: components forecasting different periods cannot be summed
    # at all, and that is true whether or not every component turned up.
    period_sets = {
        name: frozenset(zip(group["period"], group["period_type"]))
        for name, group in combined.groupby("component")
    }
    reference_name, reference = next(iter(period_sets.items()))
    for name, periods in period_sets.items():
        if periods != reference:
            only_here = sorted(p for p, _ in periods - reference)
            only_there = sorted(p for p, _ in reference - periods)
            raise ContractError(
                f"components disagree about the period set: {name} has "
                f"{only_here or 'nothing'} that {reference_name} lacks, and "
                f"lacks {only_there or 'nothing'} that {reference_name} has"
            )

    present = set(combined["component"])
    missing = [name for name in REQUIRED_COMPONENTS if name not in present]
    if missing:
        raise ContractError(
            f"balance is missing component(s): {', '.join(missing)}. A dropped "
            "component does not zero out -- it inflates implied_exports by its "
            "whole value."
        )

    wide = combined.pivot_table(
        index=["period", "period_type", "scenario"],
        columns="component",
        values="value",
        aggfunc="sum",
    ).reset_index()
    wide.columns.name = None

    # `FieldUse` is wet and `Supply` is dry, so the deduction has to be
    # shrunk before it can be subtracted from the same basis. See the module
    # docstring: this is the whole of the "field use is not demand" change,
    # and subtracting the WET volume from either side would be a basis error
    # of `FieldUse x (1 - DRY_FACTOR)`.
    wide["field_use_dry"] = (
        wide[list(SUPPLY_DEDUCTIONS)].sum(axis=1) * dry_factor()
    )
    wide["pipeline_supply"] = wide["Supply"] - wide["field_use_dry"]
    wide["local_demand"] = wide[list(DEMAND_COMPONENTS)].sum(axis=1)
    wide["implied_exports"] = (
        wide["pipeline_supply"] - wide["local_demand"] - wide["NetStorage"]
    )
    # `implied_exports` is a residual: it closes the identity by construction
    # and so can never disagree with it. A `NetExports` component is a
    # second, independently sourced number for the same quantity -- a
    # capacity-constrained dispatch rather than a residual -- and the gap
    # between them is the only thing that can catch a component being wrong.
    # Neither is preferred here: both are reported, and so is the difference.
    # The column is absent rather than NaN-filled when no NetExports file was
    # supplied, so a missing component is never read as agreement.
    if "NetExports" in wide.columns:
        wide["net_exports_discrepancy"] = wide["implied_exports"] - wide["NetExports"]
    return wide.sort_values(["period_type", "period", "scenario"]).reset_index(drop=True)


def cross_check(assembled: pd.DataFrame, n3045: pd.Series) -> pd.DataFrame:
    """Compare the balance's PowerBurn against EIA's independent series.

    ``n3045`` is deliveries to electric power in Bcf/d, indexed by month
    Period, already scaled to the same footprint as the forecast (the raw
    state series is far wider than the Permian). Returns a frame indexed by
    component with the two values, their relative difference, and a ``flag``
    of "agrees", "disagrees" or "no overlap".
    """
    monthly = assembled[assembled.period_type.isin(("bom", "month"))]
    base = monthly[monthly.scenario == "base"].set_index("period")["PowerBurn"]
    base.index = pd.PeriodIndex(base.index, freq="M")

    overlap = base.index.intersection(n3045.index)
    if len(overlap) == 0:
        return pd.DataFrame(
            [{
                "model_bcfd": float(base.mean()),
                "independent_bcfd": float("nan"),
                "relative_difference": float("nan"),
                "months_compared": 0,
                "flag": "no overlap",
            }],
            index=["PowerBurn"],
        )

    model_mean = float(base.loc[overlap].mean())
    eia_mean = float(n3045.loc[overlap].mean())
    relative = (model_mean - eia_mean) / eia_mean if eia_mean else float("inf")
    flag = "agrees" if abs(relative) <= CROSS_CHECK_TOLERANCE else "disagrees"

    return pd.DataFrame(
        [{
            "model_bcfd": model_mean,
            "independent_bcfd": eia_mean,
            "relative_difference": relative,
            "months_compared": len(overlap),
            "flag": flag,
        }],
        index=["PowerBurn"],
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+",
                        help="component contract CSVs")
    parser.add_argument("--out", type=Path, default=None,
                        help="write the assembled balance here")
    args = parser.parse_args(argv)

    assembled = assemble(args.paths)
    monthly = assembled[assembled.period_type.isin(("bom", "month"))]
    print(monthly[monthly.scenario == "base"].to_string(index=False))

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        assembled.to_csv(args.out, index=False)
        print(f"\nWrote {len(assembled)} rows to {args.out}")


if __name__ == "__main__":
    main()

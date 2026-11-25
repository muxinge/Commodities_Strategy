"""Find a float constant standing in for a quantity a component publishes.

`waha_price/src/congestion.py` carried `LOCAL_DEMAND_BCF_D = 1.8` for the
whole of its life. The components published that number every month --
Residential, Commercial, Industrial and PowerBurn summed, with FieldUse
published beside them as a deduction from supply -- swinging by about a
Bcf/d between January and July. The constant flattened the swing, the model
could not see what it was built to see, and nothing in the suite objected,
because no test asks "is this number already known?".

This asks. It reads source text only, so it stays runnable when every fetch
in the project is down.

The rule is a concept word plus a volume unit. A concept word names
something a component publishes -- demand, supply, production, storage,
burn, exports, or a named scenario of one of those. A volume unit says the
constant is a quantity rather than a price, a tariff or a ratio. Both must
be present, and no measured-fact word may be, because capacity in Bcf/d is
also a quantity and no component publishes it: it was measured off the NAGF
survey, and flagging it would make this guard noise. A noisy guard gets
switched off, which is worse than no guard.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

#: Concept word -> the contract components that already publish it. The
#: value is what the failure message tells the reader to go and read.
PUBLISHED_CONCEPTS: dict[str, str] = {
    # FieldUse is published too, but it is a deduction from supply rather
    # than a demand term -- see `balance.SUPPLY_DEDUCTIONS`.
    "DEMAND": "Residential, Commercial, Industrial, PowerBurn",
    "SUPPLY": "Supply",
    "PRODUCTION": "Supply",
    "STORAGE": "NetStorage",
    "BURN": "PowerBurn",
    "EXPORT": "NetExports",
    "RESIDENTIAL": "Residential",
    "COMMERCIAL": "Commercial",
    "INDUSTRIAL": "Industrial",
    "FIELDUSE": "FieldUse",
    # A scenario shift is a stand-in too, and a subtler one: the component
    # publishes nine scenarios of its own, and a constant shift replaces
    # all of them with one number the author picked.
    "SCENARIO": "the component's own published scenarios",
}

#: A quantity, not a price or a ratio.
VOLUME_UNITS = ("BCF_D", "BCFD", "BCF", "MMCF_D", "MMCFD", "MCF_D", "MMBTU_D", "DTH_D")

#: Name tokens that mark something no component publishes, checked
#: token-wise so MIN matches MIN and not DETERMINE. Two kinds live here.
#:
#: A measured fact: pipeline capacity is the live example -- 18.653 Bcf/d
#: came off the NAGF Origin_Dest survey, and there is no component to read
#: it from.
#:
#: A threshold: `COMPLETE_DAY_MIN_SUPPLY_BCF_D = 15.0` names Supply but
#: asks whether to TRUST a vendor's day, not what the Permian produced.
#: No component publishes a trust threshold.
NOT_PUBLISHED_WORDS = frozenset(
    {
        # measured facts
        "CAPACITY",
        "TARIFF",
        "FLARE",
        "FUEL",
        "GOR",
        "COVERAGE",
        "USD",
        "COST",
        "PRICE",
        "RATE",
        "RATIO",
        "FACTOR",
        "INTEREST",
        # thresholds and bounds
        "MIN",
        "MAX",
        "THRESHOLD",
        "LIMIT",
        "FLOOR",
        "CEILING",
        "TOLERANCE",
        "EPS",
    }
)


@dataclass(frozen=True)
class Offender:
    """One module-level constant standing in for a published quantity."""

    path: Path
    line: int
    name: str
    value: float
    published_by: str

    def __str__(self) -> str:
        return (
            f"{self.path}:{self.line} {self.name} = {self.value} "
            f"-- already published every month by {self.published_by}; "
            f"read it from the contract instead of pinning it"
        )


def _concept(name: str) -> str | None:
    """The component(s) publishing what this name refers to, or None."""
    upper = name.upper()
    tokens = set(upper.split("_"))
    # Units span token boundaries ("BCF_D"), so they match on the whole
    # name; everything else matches token-wise, so that MIN catches MIN
    # and not DETERMINE.
    if not any(unit in upper for unit in VOLUME_UNITS):
        return None
    if tokens & NOT_PUBLISHED_WORDS:
        return None
    hits = [
        pub
        for word, pub in PUBLISHED_CONCEPTS.items()
        if word in tokens or (word not in tokens and "_" in word and word in upper)
    ]
    if not hits:
        return None
    # Keep them in declaration order and drop duplicates, so
    # PRODUCTION_SCENARIO reads as one finding and not two.
    seen: list[str] = []
    for hit in hits:
        if hit not in seen:
            seen.append(hit)
    return " / ".join(seen)


def _scan_file(path: Path) -> list[Offender]:
    try:
        tree = ast.parse(path.read_text(), filename=str(path))
    except (SyntaxError, UnicodeDecodeError):
        # Not ours to judge. A file the interpreter cannot read is a
        # different problem, and silently skipping it here is better than
        # failing a hygiene scan on it.
        return []

    found: list[Offender] = []
    for node in tree.body:  # module level only -- a local is not a constant
        targets: list[ast.expr]
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if not isinstance(node.value, ast.Constant):
            continue
        if not isinstance(node.value.value, (int, float)) or isinstance(
            node.value.value, bool
        ):
            continue
        for target in targets:
            if not isinstance(target, ast.Name):
                continue
            published_by = _concept(target.id)
            if published_by is None:
                continue
            found.append(
                Offender(
                    path=path,
                    line=node.lineno,
                    name=target.id,
                    value=float(node.value.value),
                    published_by=published_by,
                )
            )
    return found


def scan_for_hardcoded_component_quantities(root: Path) -> list[Offender]:
    """Every module-level constant under `root` standing in for a component.

    `root` may be one file or a directory. Tests and fixtures are skipped
    when a directory is scanned -- the scanner's own specimen file is full
    of deliberate offenders, and a guard that fails on its own fixtures
    teaches the reader to ignore it.
    """
    root = Path(root)
    if root.is_file():
        return _scan_file(root)

    offenders: list[Offender] = []
    for path in sorted(root.rglob("*.py")):
        parts = set(path.parts)
        # A component venv lives under pricing/, and parsing three copies
        # of site-packages took 21 seconds and judged code that is not
        # ours.
        if parts & {"__pycache__", "tests", "fixtures", ".venv", "site-packages"}:
            continue
        if path.name.startswith("test_") or path.name.startswith("conftest"):
            continue
        offenders.extend(_scan_file(path))
    return offenders

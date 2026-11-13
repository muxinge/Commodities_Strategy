"""Parse Texas RRC Form G-3 gas storage reports.

Each facility is one line: operator, field, county, then five reported figures
-- max withdrawal rate, month-end working gas, prior-year working gas, the
year-on-year change, and a mid-month preliminary figure.

The reports span 2019 to today and the printed layout is not stable. Five
conventions each silently drop or corrupt a facility if mishandled:

* a blank operator cell means "same operator as the row above";
* a figure may carry a trailing asterisk pointing at a footnote, and the
  report's own totals exclude those figures;
* a cell may be left entirely empty rather than dashed -- a facility too new
  to have a prior year has no computable change -- so a row can carry fewer
  than five figures;
* the reconstructed character columns drift between rows in some vintages, by
  as much as 25 characters, so position alone cannot identify a column;
* two adjacent figures can collide into a single cell with no separating
  space, and their order in that cell need not match column order.

What holds throughout is arithmetic: the change column is working gas minus
prior year. That identity, plus the fact that a row carrying all five figures
fills the columns in order, is enough to parse every report without trusting
the geometry. Character positions are used only to break ties.

Every parse is then reconciled against the report's own published TOTALS row,
so a dropped or doubled row is a loud failure rather than a quiet wrong number.
"""
import re
import statistics
from itertools import permutations, product

import pandas as pd
from pypdf import PdfReader

DASHES = {"-", "–", "—"}
COLUMNS = [
    "max_withdrawal_mmcf_d",
    "working_gas_mmcf",
    "prior_year_mmcf",
    "yoy_change_mmcf",
    "preliminary_mmcf",
]
# The operator column starts at the left margin, so a facility line indented
# past this is one whose operator cell was left blank.
BLANK_OPERATOR_INDENT = 20
# The inventory level and the withdrawal rate are what the model consumes, so
# a mismatch there is fatal. The RRC's own subtotals occasionally disagree
# with its own rows in the secondary columns -- in July 2024 a newly added
# facility was left out of the preliminary subtotal -- so those are recorded
# instead of refused.
REQUIRED = ("max_withdrawal_mmcf_d", "working_gas_mmcf")
CELL = re.compile(r"\S+(?: \S+)*?(?=\s{2,}|$)")
# Thousands grouping is what separates collided figures: '3,8124' can only
# be '3,812' and '4', because '3,8124' is not validly grouped.
GROUPED = r"\d{1,3}(?:,\d{3})*"
FIGURE_IN_CELL = re.compile(
    rf"\({GROUPED}\)\*?|{GROUPED}\*?|[-\u2013\u2014]"
)
NOT_A_FACILITY = re.compile(r"\bTOTALS\b|Subtotal", re.I)


def _cells(line):
    """[(text, end column)] for each whitespace-delimited cell in a line."""
    return [
        (match.group().strip(), match.end())
        for match in CELL.finditer(line)
        if match.group().strip()
    ]


def _figure(token):
    """Reported figure -> (value, footnoted).

    Value is None when the operator reported a dash. Accounting parentheses
    mean negative. A trailing asterisk is a footnote marker, not part of the
    number -- and the report's own totals exclude footnoted figures, so the
    marker has to be carried through for reconciliation to balance.
    """
    token = token.strip()
    footnoted = token.endswith("*")
    token = token.rstrip("*").strip()
    if token in DASHES:
        return None, footnoted
    negative = token.startswith("(") and token.endswith(")")
    digits = token.strip("()").replace(",", "")
    if not re.fullmatch(r"\d+", digits):
        raise ValueError(f"not a reported figure: {token!r}")
    return (-int(digits) if negative else int(digits)), footnoted


def _is_figure(token):
    try:
        _figure(token)
    except ValueError:
        return False
    return True


def _figure_group(text, end):
    """A cell as [(figure, end)], or None if it is not made only of figures.

    Usually one figure. Two collided columns come back as two, each with its
    own end position recovered from where it sits inside the cell. Decomposing
    strictly -- rather than testing the whole cell as one figure first -- is
    what catches digits that merged without a separator.
    """
    pieces = list(FIGURE_IN_CELL.finditer(text))
    if not pieces:
        return None
    if "".join(piece.group() for piece in pieces) != text:
        return None
    return [(piece.group(), end - (len(text) - piece.end())) for piece in pieces]


def _split_cells(line):
    """(labels, figure groups) for a line, or (None, None) if not tabular.

    Cells are classified by whether they parse as figures, never by position.
    Once figures begin, every later cell must also be figures.
    """
    labels, groups = [], []
    for text, end in _cells(line):
        group = _figure_group(text, end)
        if group is not None:
            groups.append(group)
        elif groups:
            return None, None
        else:
            labels.append(text)
    return labels, groups


def figure_columns(lines):
    """Right edge of each figure column, learned from the report itself.

    Taken as the median position across the complete facility rows. The
    Subtotals row is not a usable template -- in some vintages it is padded
    differently from the data rows -- and clustering every figure on the page
    picks up the historical summary table underneath.
    """
    patterns = []
    for line in lines:
        if NOT_A_FACILITY.search(line):
            continue
        labels, groups = _split_cells(line)
        if not groups or len(labels) < 2:
            continue
        figures = [figure for group in groups for figure in group]
        if len(figures) == len(COLUMNS):
            patterns.append([end for _, end in figures])
    if not patterns:
        raise ValueError("no complete facility rows; cannot locate columns")
    return [
        statistics.median(pattern[i] for pattern in patterns)
        for i in range(len(COLUMNS))
    ]


def _values(figures, pick):
    """{column: value} for one candidate assignment of figures to columns."""
    return {
        COLUMNS[column]: _figure(figures[index][0])[0]
        for index, column in enumerate(pick)
    }


def _balances(values):
    """Is the change column working gas minus prior year?

    A dashed prior year counts as zero: a facility in its first year shows its
    whole balance as the change. Returns None when the identity cannot be
    tested, which is what lets a testable reading outrank an untestable one.
    """
    working = values.get("working_gas_mmcf")
    change = values.get("yoy_change_mmcf")
    if working is None or change is None:
        return None
    return change == working - (values.get("prior_year_mmcf") or 0)


def _picks(count):
    """Order-preserving ways to place `count` figures into the columns."""
    if count == len(COLUMNS):
        return [tuple(range(len(COLUMNS)))]
    from itertools import combinations

    return list(combinations(range(len(COLUMNS)), count))


def _orderings(groups):
    """Figure sequences to try, permuting only within collided cells."""
    for choice in product(*(permutations(group) for group in groups)):
        yield [figure for part in choice for figure in part]


# A reading that satisfies the change identity beats one that cannot be
# tested, which in turn beats one that contradicts it.
CONFIRMED, UNTESTABLE, CONTRADICTED = 0, 1, 2


def _best_reading(groups, columns):
    """(figures, pick) for the most defensible reading of one row."""
    best = None
    for figures in _orderings(groups):
        if len(figures) > len(COLUMNS):
            continue
        for pick in _picks(len(figures)):
            balanced = _balances(_values(figures, pick))
            rank = (
                UNTESTABLE
                if balanced is None
                else CONFIRMED
                if balanced
                else CONTRADICTED
            )
            offset = sum(
                abs(figures[index][1] - columns[column])
                for index, column in enumerate(pick)
            )
            if best is None or (rank, offset) < best[0]:
                best = ((rank, offset), figures, pick)
    if best is None:
        return None, None
    return best[1], best[2]


def _facility(line, previous_operator, columns):
    """(record, operator) for a facility line, else (None, previous)."""
    if NOT_A_FACILITY.search(line):
        return None, previous_operator
    labels, groups = _split_cells(line)
    if not groups:
        return None, previous_operator
    indent = len(line) - len(line.lstrip())
    if len(labels) == 3:
        operator, field, county = labels
    elif len(labels) == 2 and indent >= BLANK_OPERATOR_INDENT:
        operator, (field, county) = previous_operator, labels
    else:
        return None, previous_operator
    if operator is None:
        return None, previous_operator

    figures, pick = _best_reading(groups, columns)
    if figures is None:
        return None, previous_operator
    values = _values(figures, pick)
    footnotes = tuple(
        COLUMNS[column]
        for index, column in enumerate(pick)
        if _figure(figures[index][0])[1]
    )
    record = dict(
        operator=operator.rstrip("*").strip(),
        field=field.strip(),
        county=county.strip(),
        footnotes=footnotes,
        **{column: values.get(column) for column in COLUMNS},
    )
    return record, record["operator"]


def _lines(path):
    for page in PdfReader(path).pages:
        yield from page.extract_text(extraction_mode="layout").splitlines()


def published_totals(path):
    """The report's own TOTALS row, used to prove the parse lost nothing."""
    for line in _lines(path):
        if "TOTALS" not in line:
            continue
        parts = re.split(r"\s{2,}", line.strip())
        figures = parts[parts.index("TOTALS") + 1:]
        if len(figures) != len(COLUMNS):
            continue
        try:
            return {
                column: value
                for column, (value, _) in zip(COLUMNS, map(_figure, figures))
            }
        except ValueError:
            continue
    raise ValueError(f"no TOTALS row found in {path}")


def parse_report(path):
    """Every facility in one monthly report, as a DataFrame.

    Raises if the parsed rows do not add up to the report's own published
    totals.
    """
    lines = list(_lines(path))
    columns = figure_columns(lines)
    rows = []
    operator = None
    for line in lines:
        record, operator = _facility(line, operator, columns)
        if record is not None:
            rows.append(record)
    facilities = pd.DataFrame(rows)
    reconciliation = {}
    for column, published in published_totals(path).items():
        if published is None:
            continue
        counted = facilities[column].where(
            ~facilities.footnotes.apply(lambda flagged: column in flagged)
        )
        parsed = int(counted.sum())
        reconciliation[column] = dict(
            parsed=parsed, published=published, difference=parsed - published
        )
        if parsed != published and column in REQUIRED:
            raise ValueError(
                f"{path}: parsed {column} does not reconcile with the report "
                f"({parsed:,} parsed vs {published:,} published)"
            )
    facilities.attrs["reconciliation"] = reconciliation
    return facilities

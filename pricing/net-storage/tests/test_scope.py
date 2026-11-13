"""The Permian storage footprint: which facilities are in scope, and why."""
import json
from pathlib import Path

CONFIG = Path(__file__).parent.parent / "config" / "permian_storage_facilities.json"
NEW_MEXICO_PERMIAN_COUNTIES = {"Eddy", "Lea"}


def facilities():
    return json.loads(CONFIG.read_text())["facilities"]


def test_the_footprint_is_seven_facilities():
    assert len(facilities()) == 7


def test_both_new_mexico_fields_are_in_the_permian():
    """Washington Ranch (Eddy) and Grama Ridge (Lea). New Mexico has no San
    Juan Basin storage, so the EIA statewide series needs no basin split."""
    new_mexico = [f for f in facilities() if f["State"].upper().startswith("N")]
    assert len(new_mexico) == 2
    assert {f["County"].title() for f in new_mexico} <= NEW_MEXICO_PERMIAN_COUNTIES


def test_new_mexico_capacity_reconciles_with_the_eia_state_total():
    """59,738 MMcf from EIA equals the two fields exactly, which is what
    proves the statewide series covers these two and nothing else."""
    new_mexico = [f for f in facilities() if f["State"].upper().startswith("N")]
    assert sum(f["work_cap"] for f in new_mexico) == 59_738_000


def test_new_mexico_dominates_the_footprint():
    all_facilities = facilities()
    new_mexico = sum(
        f["work_cap"] or 0 for f in all_facilities if f["State"].upper().startswith("N")
    )
    total = sum(f["work_cap"] or 0 for f in all_facilities)
    assert new_mexico / total > 0.75

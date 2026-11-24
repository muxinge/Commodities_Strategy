"""The solver this component's price comes from.

The Waha price we publish is a dual variable, not a primal one. A solver
that finds the right allocation but cannot hand back the shadow price on
the balance constraint is no use to us at all, so that is what gets
tested here rather than merely that the import works.
"""

import pytest


def test_the_solver_is_installed_and_returns_a_dual():
    """A trivial LP whose dual is known by hand: maximise 3x subject to
    x <= 10. The dual on the capacity constraint is 3, and a solver that
    cannot return it is useless to this component."""
    from amplpy import AMPL

    ampl = AMPL()
    ampl.option["solver"] = "highs"
    ampl.eval("var x >= 0; maximize obj: 3*x; subject to cap: x <= 10;")
    ampl.solve()
    assert ampl.get_variable("x").value() == pytest.approx(10.0)
    assert ampl.get_constraint("cap").dual() == pytest.approx(3.0)


def test_the_solver_modules_are_declared_in_requirements():
    """`amplpy` does not pull the solver in. A fresh
    `pip install -r requirements.txt` that gives the bindings and no solver
    fails the test above -- which is the one artefact proving this
    environment can return a dual -- so the modules have to be declared
    where the install is reproducible from."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    declared = (root / "requirements.txt").read_text()
    assert "ampl-module-base" in declared
    assert "ampl-module-highs" in declared

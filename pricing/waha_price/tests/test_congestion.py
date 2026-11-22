"""Tests for `q(u, summer)`, the congestion frequency curve.

`q` answers one question: given a month's pipeline utilisation, what fraction
of that month's days print a negative Waha price? Everything downstream — the
expected price, the coverage of the forecast interval — is built on it, so the
shape of this curve is the shape of the model.

The sharpest tests here are the seasonal ones. A `q` fitted on utilisation
alone is not merely less accurate; it is wrong in the one regime the forecast
horizon actually sits in. Summer 2026 ran 85-87% utilisation — the highest in
the panel — with ZERO negative days, and a seasonless `q` read that
utilisation as near-certain binding and predicted -$2.41 where +$1.97
realised. `test_the_summer_2026_months_are_not_predicted_to_bind` is the
regression guard for exactly that error.
"""
import pytest

from congestion import Q_MAX, fit, monthly_panel


def test_half_the_days_bind_near_the_measured_threshold():
    """Measured on non-summer months: 50% at 78.6% utilisation."""
    assert fit(monthly_panel()).half_bind_util == pytest.approx(0.786, abs=0.02)


def test_summer_is_inside_q_and_lowers_the_binding_share():
    """Summer runs 31 negative days out of 178 (17.4%) against 150 out of
    322 (46.6%) otherwise, day-weighted over this panel. A q without this
    term predicted -$2.41 where +$1.97 realised."""
    f = fit(monthly_panel())
    assert f.summer_coef < 0
    assert f.q(0.86, summer=True) < 0.5 < f.q(0.86, summer=False)


def test_the_summer_2026_months_are_not_predicted_to_bind():
    """2026-07..10 ran 85-87% utilisation with ZERO negative days. This is
    the regression guard for the error that drove coverage to 16%."""
    f = fit(monthly_panel())
    for u in (0.848, 0.863, 0.866, 0.858):
        assert f.q(u, summer=True) < 0.35


def test_q_is_monotone_increasing_in_utilisation():
    f = fit(monthly_panel())
    qs = [f.q(u, summer=False) for u in (0.70, 0.75, 0.80, 0.85, 0.90)]
    assert qs == sorted(qs)


def test_q_is_bounded_in_the_unit_interval_beyond_the_observed_range():
    f = fit(monthly_panel())
    for u in (0.95, 1.00, 1.20):
        assert 0.0 <= f.q(u, summer=False) <= 1.0


def test_q_never_claims_certainty_beyond_the_observed_range():
    """Seven non-summer months sit between 81.3% and 82.2% utilisation --
    essentially one level -- and their shares run 0.476, 0.588, 0.714, 0.895,
    1.000, 1.000, 1.000. The data says that utilisation does not determine
    the share, so a logit extrapolated past its support must not claim a
    point mass it never observed.

    This matters downstream, not just philosophically. `dispersion` draws the
    realised share from a Beta whose variance is proportional to q(1-q), so
    q = 1.0 is a draw with ZERO spread -- and the forecast spends almost all
    of its time in the 87-94% band where an unclamped q saturates. The fan
    would collapse to the residual bootstrap alone, at precisely the
    utilisations nobody has observed."""
    f = fit(monthly_panel())
    assert f.q(0.95, summer=False) <= Q_MAX
    assert f.q(1.20, summer=False) <= Q_MAX


def test_the_panel_carries_the_measured_daily_counts():
    p = monthly_panel()
    assert len(p) == 25
    assert p.days.sum() == 500
    assert int((p.share * p.days).round().sum()) == pytest.approx(181, abs=2)

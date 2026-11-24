"""Tests for `q(u, summer)`, the congestion frequency curve.

`q` answers one question: given a month's pipeline utilisation, what fraction
of that month's days print a negative Waha price? Everything downstream — the
expected price, the coverage of the forecast interval — is built on it, so the
shape of this curve is the shape of the model.

The sharpest tests here are the seasonal ones, and the argument behind them
is thinner than it was. Summer 2026 ran 84.9% and 86.4% utilisation — the two
highest months in the panel — with ZERO negative days, and a seasonless `q`
fitted on these 56 months puts them at 0.503 and 0.631, which through the
basis line prices them at -$0.22 and -$1.02 against the +$1.75 and +$2.00
they printed. `test_the_summer_2026_months_are_not_predicted_mostly_to_bind`
is the regression guard for exactly that error.

What this docstring used to say — that a seasonless `q` reads the top of the
panel as NEAR-CERTAIN binding, and predicted -$2.41 where +$1.97 realised —
was measured on 25 months and does not reproduce. Dropping the season term
now moves the utilisation slope only from 37.07 to 33.96 and the half-binding
point from 82.5% to 84.8%, a level 2026-08 reached. The seasonless curve is
wrong about these two months, not catastrophically wrong about the shape of
the curve, and `congestion.py`'s module docstring carries the full
re-measurement.
"""
import pytest

from congestion import Q_MAX, fit, monthly_panel, panel_inputs


@pytest.fixture(scope="module")
def panel():
    """The panel, assembled once. `panel_inputs()` reads the published
    balance, which costs four fetches; seven tests should not pay for it
    seven times."""
    return monthly_panel(**panel_inputs())


@pytest.fixture(scope="module")
def qfit(panel):
    return fit(panel)


def test_half_the_days_bind_near_the_measured_threshold(qfit):
    """Measured on non-summer months: 50% at 82.5% utilisation.

    It was 78.6% when this panel was 25 months long, a flat 1.8 Bcf/d of
    local demand and no storage term. The threshold moved 3.9 points on
    real inputs over 56 months, which is the size of the error the constant
    was hiding."""
    assert qfit.half_bind_util == pytest.approx(0.825, abs=0.02)


def test_summer_is_inside_q_and_lowers_the_binding_share(qfit):
    """Summer runs 74 negative days out of 375 (19.7%) against 188 out of
    760 (24.7%) otherwise, day-weighted over this panel. A q without this
    term predicted -$2.41 where +$1.97 realised.

    The gap USED to be 17.4% against 46.6%, on 25 months. Nearly three more
    years of data more than halve the seasonal effect, so the mechanism survives
    and its magnitude does not: the 25-month reading was mostly the 2024
    squeeze happening to fall outside summer."""
    assert qfit.summer_coef < 0
    assert qfit.q(0.86, summer=True) < 0.5 < qfit.q(0.86, summer=False)


def test_the_summer_2026_months_are_not_predicted_mostly_to_bind(panel, qfit):
    """2026-07 and 2026-08 ran 84.9% and 86.4% utilisation with ZERO
    negative days. The guard reads the panel's own utilisation rather than
    numbers typed in, because those numbers came from a numerator that no
    longer exists.

    The margin has NARROWED and that is reported, not smoothed over: q is
    0.307 and 0.439 against a realised share of zero, where the 25-month
    fit put both below 0.35. The model still does not say these months
    mostly bind, which is the error that drove coverage to 16%, but it is
    closer to saying it than it was."""
    summer_2026 = panel[panel.summer & (panel.month.astype(str) >= "2026-01")]
    assert len(summer_2026) == 2
    assert (summer_2026.share == 0.0).all()
    for u in summer_2026.util:
        assert qfit.q(u, summer=True) < 0.5


def test_q_is_monotone_increasing_in_utilisation(qfit):
    f = qfit
    qs = [f.q(u, summer=False) for u in (0.70, 0.75, 0.80, 0.85, 0.90)]
    assert qs == sorted(qs)


def test_q_is_bounded_in_the_unit_interval_beyond_the_observed_range(qfit):
    f = qfit
    for u in (0.95, 1.00, 1.20):
        assert 0.0 <= f.q(u, summer=False) <= 1.0


def test_q_never_claims_certainty_beyond_the_observed_range(qfit):
    """Five non-summer months sit between 81.5% and 82.1% utilisation --
    essentially one level -- and their shares run 0.619, 0.895, 1.000, 1.000,
    0.524 (2025-12, 2026-02, 2026-03, 2026-05, 2026-06). The data says that
    utilisation does not determine the share, so a logit extrapolated past
    its support must not claim a point mass it never observed.

    The 25-month panel read this as SEVEN months between 81.3% and 82.2% with
    shares 0.476/0.588/0.714/0.895/1.000/1.000/1.000. Neither the count nor
    the list survived the move to real demand and storage inputs, because the
    utilisation denominator they were measured on no longer exists. The claim
    they were offered as evidence for did survive, which is why the test is
    still here and the docstring is not the old one.

    This matters downstream, not just philosophically. `dispersion` draws the
    realised share from a Beta whose variance is proportional to q(1-q), so
    q = 1.0 is a draw with ZERO spread -- and the forecast runs in the 83-97%
    band, where off-summer an unclamped q passes 0.95 at 90.4% and reaches
    0.990 by 95%. The fan would collapse towards the residual bootstrap
    alone, at precisely the utilisations nobody has observed."""
    f = qfit
    assert f.q(0.95, summer=False) <= Q_MAX
    assert f.q(1.20, summer=False) <= Q_MAX


def test_the_panel_carries_the_measured_daily_counts(panel):
    """56 months, 1,135 prints, 262 of them negative. Was 25 months and 500
    prints: the panel is now bounded by the published balance (2022-01,
    where STEO's archive starts carrying the Permian breakout, to 2026-08,
    the last month net storage and field use have both reported) rather
    than by how much daily price history happened to be on disk."""
    assert len(panel) == 56
    assert panel.month.astype(str).min() == "2022-01"
    assert panel.month.astype(str).max() == "2026-08"
    assert panel.days.sum() == 1135
    assert int((panel.share * panel.days).round().sum()) == pytest.approx(262, abs=2)


def test_the_months_trimmed_for_the_balance_are_named_not_silent(panel):
    """The price series reaches 2021-01 and 2026-11; the balance does not.
    Trimming the ends is correct and is recorded, so a reader asking "why
    56 months?" gets an answer from the frame instead of from arithmetic."""
    trimmed = panel.attrs["trimmed_to_balance"]
    assert "2021-01" in trimmed and "2026-11" in trimmed
    assert panel.attrs["spot_source"] == "NGTXOASI GNXF.xlsx"


def test_the_longer_panel_is_what_makes_utilisation_explain_the_price(panel):
    """The reason for all of this. On 25 months of a flat-demand numerator,
    utilisation explained 4.7% of the variance in the monthly price level.
    On 56 months of published demand and storage it explains 56%. The
    mechanism was always there; the panel was too short and its numerator
    too blunt to see it."""
    r2 = panel.util.corr(panel.price) ** 2
    assert r2 > 0.45, r2


# --------------------------------------------------------------------------
# Local demand stopped being a constant
# --------------------------------------------------------------------------


def test_local_demand_is_an_argument_not_a_constant():
    """`LOCAL_DEMAND_BCF_D = 1.8` stood in the numerator of this module's
    regressor while the demand component published the real series every
    month. It is an argument now, with no default, so no caller can fall
    back to a number nobody measured."""
    import inspect

    import congestion

    assert not hasattr(congestion, "LOCAL_DEMAND_BCF_D")
    parameters = inspect.signature(congestion.monthly_panel).parameters
    assert "local_demand" in parameters
    assert parameters["local_demand"].default is inspect.Parameter.empty


def test_seasonal_local_demand_moves_utilisation(panel):
    """A flat 1.8 discarded the seasonal swing in exactly the months the
    model failed. The swing is about a tenth of a Bcf/d against a 20 Bcf/d
    numerator -- small, which is why a constant looked defensible, and real,
    which is why it was not."""
    assert panel.util.std() > 0
    assert panel.local_demand.nunique() > 1


def test_utilisation_nets_storage_the_way_the_balance_identity_does():
    """`balance.py` defines implied exports as supply minus local demand
    minus net storage. Utilisation is that quantity over takeaway, so
    leaving storage out made this regressor a different thing from the one
    the balance publishes -- small in magnitude, wrong in kind."""
    from congestion import monthly_panel, panel_inputs

    inputs = panel_inputs()
    p = monthly_panel(**inputs).set_index("month")
    with_storage = p.util
    p_no_storage = monthly_panel(
        local_demand=inputs["local_demand"],
        net_storage=inputs["net_storage"] * 0.0,
    ).set_index("month").util
    assert not with_storage.equals(p_no_storage)


def test_a_month_with_no_published_demand_is_refused_not_guessed():
    """The old constant meant a month always had a numerator. Now a month
    the demand component has not reached must stop the panel, because the
    alternative is a silently shorter regression than the one documented."""
    import pandas as pd
    import pytest

    from congestion import monthly_panel, panel_inputs

    inputs = panel_inputs()
    holed = inputs["local_demand"].copy()
    holed.iloc[len(holed) // 2] = pd.NA
    with pytest.raises(ValueError, match="do not cover"):
        monthly_panel(local_demand=holed, net_storage=inputs["net_storage"])

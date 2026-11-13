"""Fast offline checks of the pure model functions plus data sanity checks (skipped if local data is missing).
Run: python -m pytest tests -q"""
import numpy as np, pandas as pd, pytest
from permian import config as C, model


def test_naive_uses_weighted_same_month_average():
    y = pd.Series([10.0, 20.0, 30.0], index=pd.to_datetime(["2023-01-01", "2024-01-01", "2025-01-01"]))
    out = model.naive(y, pd.DatetimeIndex(["2026-01-01"]))
    assert out[0] == pytest.approx((30 * 3 + 20 * 2 + 10 * 1) / 6)


def test_ensemble_weights_sum_to_one_and_favor_accurate_method():
    bt = pd.DataFrame({"actual": [1.0, 2.0, 3.0, 4.0], "reg": [1.0, 2.0, 3.0, 4.0], "ets": [2.0, 3.0, 4.0, 5.0], "naive": [0.0, 1.0, 2.0, 3.0]})
    w = model.ensemble_weights(bt)
    assert sum(w) == pytest.approx(1.0) and w[0] > w[1] and w[0] > w[2]


def test_rel_quantiles_bracket_zero_for_unbiased_errors():
    rng = np.random.default_rng(0); ens = pd.Series(np.full(500, 100.0))
    bt = pd.DataFrame({"actual": 100.0 * (1 + rng.normal(0, 0.05, 500))})
    lo, hi = model.rel_quantiles(bt, ens)
    assert lo < 0 < hi


def test_config_consistency():
    assert set(C.COMPONENTS) == {"Residential", "Commercial", "Industrial", "Field Use"}
    assert set(C.SHARE) == {"Residential", "Commercial", "Industrial"}
    assert all(0 < v <= 1 for s in C.SHARE.values() for v in s.values())


@pytest.mark.skipif(not C.OCD_FILE.exists(), reason="OCD file not built")
def test_ocd_nm_permian_gas_is_plausible():
    from permian.sources import ocd
    g = ocd.nm_permian_gas() / 1e6 / ocd.nm_permian_gas().index.days_in_month   # Bcf/d
    assert g.iloc[-1] > 5 and g.iloc[-1] < 20        # Eddy+Lea ~11 Bcf/d in 2026
    assert not g.isna().any()


@pytest.mark.skipif(not (C.RRC_DIR / "permian_gas_disposition_monthly.csv").exists(), reason="RRC data not built")
def test_rrc_lease_fuel_rate_is_small_positive_fraction():
    from permian.sources import rrc
    _, rate = rrc.lease_fuel()
    assert 0.005 < rate.iloc[-12:].mean() < 0.05

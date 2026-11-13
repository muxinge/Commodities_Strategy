"""Inventory-dependent injection and withdrawal limits (ratchets).

Deliverability is not constant. A full field withdraws fast because pressure
supports the flow, and slows as it empties; injection does the reverse. EIA
documents the effect, the MathWorks webinar piecewise-linearises it so the
optimization stays an LP, and it is plainly visible in seven years of Permian
history -- Keystone's observed maximum injection falls from ~101 to ~31 MMcf/d
as it fills, while withdrawal rises from ~14 to ~97.

Without ratchets the optimizer will schedule a full-rate withdrawal from a
nearly empty facility, which is physically impossible and inflates `S_net`.

**Shape from the data, level from the reported rate.** Observed monthly-average
rates are far below reported daily maxima -- a month never runs flat out -- so
the observed envelope is used only for its *shape*, normalised to peak at 1.0,
and scaled by the published maximum rate.
"""
import numpy as np
import pandas as pd

DEFAULT_BINS = 5
MIN_OBSERVATIONS = 3
# Observed history shows no withdrawals at low fill -- the field is refilling
# then -- so the envelope would read zero there. That is an inference gap, not
# a physical block, and a zero bound would stop the optimizer drawing down a
# low field at all. Floor the envelope at this fraction of peak capability.
SHAPE_FLOOR = 0.15


def _shape(fill, rate, bins):
    """Normalised capability envelope against fill fraction."""
    edges = np.linspace(0.0, 1.0, bins + 1)
    middles, peaks = [], []
    for low, high in zip(edges[:-1], edges[1:]):
        inside = (fill >= low) & (fill < high if high < 1.0 else fill <= high)
        if inside.sum() >= MIN_OBSERVATIONS:
            middles.append((low + high) / 2)
            peaks.append(float(rate[inside].max()))
    if len(middles) < 2:
        raise ValueError("not enough populated inventory bins to shape a ratchet")
    peaks = np.maximum(np.array(peaks), 0.0)
    if peaks.max() <= 0:
        raise ValueError("no positive rates observed")
    return np.array(middles), np.maximum(peaks / peaks.max(), SHAPE_FLOOR)


def _monotone(values, increasing):
    """Force a monotone envelope, so the LP bound never moves the wrong way."""
    out = np.maximum.accumulate(values) if increasing else np.maximum.accumulate(values[::-1])[::-1]
    return out


def estimate_ratchets(inventory, peak_inject_bcf_d, peak_withdraw_bcf_d,
                      capacity_bcf=None, bins=DEFAULT_BINS):
    """Piecewise-linear rate limits against fill fraction.

    `inventory` is the monthly working-gas series in Bcf. Capacity defaults to
    the observed peak, which is a lower bound on the certificated figure. The
    envelope is floored at `SHAPE_FLOOR` of peak capability -- see the note
    there; that floor is an assumption, not an observation.
    """
    capacity = float(capacity_bcf or inventory.max())
    change = inventory.diff().dropna()
    days = pd.Series(change.index.days_in_month, index=change.index)
    rate = change / days
    opening = inventory.shift(1).reindex(change.index)
    fill = (opening / capacity).to_numpy()

    inject_fill, inject_shape = _shape(fill, rate.clip(lower=0).to_numpy(), bins)
    withdraw_fill, withdraw_shape = _shape(fill, (-rate).clip(lower=0).to_numpy(), bins)
    grid = sorted(set(inject_fill) | set(withdraw_fill))
    inject = np.interp(grid, inject_fill, _monotone(inject_shape, increasing=False))
    withdraw = np.interp(grid, withdraw_fill, _monotone(withdraw_shape, increasing=True))
    return pd.DataFrame(
        dict(
            fill=grid,
            max_inject_bcf_d=inject * peak_inject_bcf_d,
            max_withdraw_bcf_d=withdraw * peak_withdraw_bcf_d,
        )
    )


def rate_limit(ratchets, fill, direction):
    """Interpolated limit in Bcf/day at a given fill fraction."""
    column = f"max_{direction}_bcf_d"
    return float(np.interp(fill, ratchets.fill, ratchets[column]))


def observed_rate_caps(inventory, quantile=1.0):
    """Monthly rate caps in Bcf/day, calibrated to observed throughput.

    Nameplate deliverability is the wrong scale for a monthly model. It is the
    rate a facility can hold for an instant, not for a month, and the sum
    across seven facilities assumes they all run flat out together. Across
    seven years the largest monthly withdrawal averaged 0.38 Bcf/day against
    1.763 Bcf/day of nameplate -- 22%. Using nameplate lets the optimizer
    cycle the whole basin in a month, which has never happened.

    These caps are therefore the observed extremes, which is conservative in
    the other direction: the future may exceed the past.
    """
    change = inventory.diff().dropna()
    rate = change / pd.Series(change.index.days_in_month, index=change.index)
    return {
        "inject": float(rate[rate > 0].quantile(quantile)),
        "withdraw": float((-rate[rate < 0]).quantile(quantile)),
    }

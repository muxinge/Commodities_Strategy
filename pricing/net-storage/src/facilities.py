"""Derive storage facility physical parameters from the reported history.

The G-3 reports publish the maximum withdrawal rate but not working capacity,
the injection rate, fuel retention or fees. What can be grounded in data is
grounded; the rest is declared as an assumption and carried alongside the
value, so nothing downstream can mistake a guess for a measurement.
"""
import pandas as pd

# Injection capacity is not published. The observed maximum monthly injection
# and withdrawal rates come out symmetric within about 10% at every facility,
# so injection capacity is taken as equal to the reported withdrawal rate
# rather than scaled by an invented ratio. See test_facilities.py.
INJECTION_EQUALS_WITHDRAWAL = 1.0


def derive_parameters(history, fields):
    """{facility: {parameter: value, ..., 'provenance': {...}}}"""
    frame = history[history.field.isin(fields)].copy()
    frame["month"] = pd.PeriodIndex(frame.month, freq="M")
    out = {}
    for field, group in frame.groupby("field"):
        inventory = group.set_index("month").working_gas_mmcf.dropna().sort_index()
        if inventory.empty:
            continue
        change = inventory.diff().dropna()
        per_day = change / pd.Series(
            change.index.days_in_month, index=change.index
        )
        reported_rate = float(group.max_withdrawal_mmcf_d.max())
        values = dict(
            county=group.county.iloc[0],
            operator=group.operator.iloc[-1],
            max_withdrawal_mmcf_d=reported_rate,
            max_injection_mmcf_d=reported_rate * INJECTION_EQUALS_WITHDRAWAL,
            working_capacity_mmcf=float(inventory.max()),
            min_observed_mmcf=float(inventory.min()),
            latest_working_gas_mmcf=float(inventory.iloc[-1]),
            latest_month=str(inventory.index[-1]),
            observed_inject_mmcf_d=float(per_day.max()),
            observed_withdraw_mmcf_d=float(-per_day.min()),
            months_reported=int(len(inventory)),
        )
        values["provenance"] = {
            "county": "reported",
            "operator": "reported",
            "max_withdrawal_mmcf_d": "reported",
            "max_injection_mmcf_d": "assumed",
            "working_capacity_mmcf": "observed",
            "min_observed_mmcf": "observed",
            "latest_working_gas_mmcf": "reported",
            "latest_month": "reported",
            "observed_inject_mmcf_d": "observed",
            "observed_withdraw_mmcf_d": "observed",
            "months_reported": "observed",
        }
        out[field] = values
    return out

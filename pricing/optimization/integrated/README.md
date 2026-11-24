# Joint gas, power and storage allocation

Connects the six previously separate component exercises through one physical
gas balance. A daily, single-node, mixed-integer stochastic model. The
production forecasting code and the standalone storage optimizer are
untouched.

**All demonstration inputs are synthetic, and
[`../UPGRADE_VALIDATION.json`](../UPGRADE_VALIDATION.json) records
`production_runs: 0`.** This is a reduced local-service planning problem with
controllable production — not a full Permian market clearing, not a Waha price
forecast, and not a replacement for the nine-scenario forecast contract. Net
exports is excluded.

## What this is

The gas identity, in Bcf/day:

```text
gross production + firm purchases + spot purchases + withdrawals
  = residential + commercial + industrial + field use + power burn + injections
```

Field use equals the supplied producer-specific fractions times gross
production, and net takeaway is after that field consumption. Marketed STEO
supply is **not** automatically interpreted as gross capacity, and its
field-use forecast is not subtracted twice. Power burn is dispatched
generation × each unit's heat rate × 24 hours, divided by the explicitly
supplied MMBtu/Bcf heat content.

| Part | The six component exercises | This joint model |
| --- | --- | --- |
| Gas allocation | Each folder had its own objective | One balance allocates production, firm purchases, spot gas and storage withdrawals to fixed sector requirements, endogenous power burn and injection |
| Field use | An independent demand forecast | A fraction of **gross production before field use**, counted once |
| Production | No starting-state ramp constraint | Starting production, producer ramps, minima/capacities and net takeaway limits |
| Power | Independent minimum-fuel dispatch | Binary on/start/stop, initial output, minimum stable generation, startup/shutdown ramp allowances, operating/start costs, committed capacity headroom |
| Storage | Constant rate caps, terminal equality | Multiple assets, inventory-dependent concave rate envelopes, injection/withdrawal efficiencies, standing loss, binary direction, terminal floor, explicit inventory credit |
| Uncertainty | Independent perfect-information solves | Common firm nominations for the whole horizon plus common first-day commitments; scenario-specific recourse |
| Risk | No common risk objective | Expected total system cost plus a weighted cost CVaR |
| Inputs | Component-specific formats | Full index validation, explicit units/basis/node, provenance roles, freshness limits, and a daily forecast-contract adapter |
| Reporting | Standalone decisions | Expected, tail and worst-case costs; firm nominations; daily component allocations and residual checks |

The model file is `model.mod`. The runner writes matching `.dat` and `.run`
files to a separate generated directory per AMPL invocation. Default reports
are `results/run.json` and `results/run.csv`; generated inputs, production
inputs and full decision reports are all gitignored. JSON carries the complete
validated decision vector, objective reconstruction, input hash, completion
timestamp, assumptions and provenance. CSV gives each scenario/day's
production, sector loads, field use, power burn, net storage, firm/spot
purchases and gas-balance residual.

## Running it

The same three environment variables the parent guide documents are required
first — see [`../README.md`](../README.md) and [`../AMPL.md`](../AMPL.md).
Then, from the repo root:

```bash
# AMPL + HiGHS, with a perfect-information benchmark for comparison
.venv/bin/python pricing/optimization/joint.py --demo --benchmark

# the independent HiGHS reference solve -- NOT an AMPL execution
.venv/bin/python pricing/optimization/joint.py --demo --engine reference --benchmark

# write the full required-input template (every numeric value null)
.venv/bin/python pricing/optimization/joint.py \
    --write-template pricing/optimization/integrated/generated/assets.production.json

# validate a completed, verified input file before attempting a solve
.venv/bin/python pricing/optimization/joint.py \
    --input pricing/optimization/integrated/generated/assets.production.json --validate-only

# supply existing demand contract CSVs, with matching node, scenarios and days
.venv/bin/python pricing/optimization/joint.py \
    --input pricing/optimization/integrated/generated/assets.production.json \
    --demand-contract /path/to/demand_contract.csv --benchmark
```

A demo run prints the objective block and
`Saved pricing/optimization/integrated/results/run.json`. On the current
environment it reports expected cost **$1,296,999.46**, CVaR
**$2,156,901.97**, objective **$1,836,224.95**, max violation **9.3e-10**, 163
variables and 248 constraints.

Both engines impose a 30-second solver limit and request relative MIP gap
`1e-9`. Limit or infeasible statuses do not produce an optimal-result report.
No licence is changed by the runner.

## Testing it

The joint model has no suite of its own; it is covered by the parent
component's, with the three environment variables exported:

```bash
.venv/bin/python -m unittest discover -s pricing/optimization     # 29 passed
```

`test_joint.py` holds the joint tests, `test_optimization.py` the six
component ones. The independent behaviour tests cover gas/electric
conservation, field-use accounting, power fuel conversion, nonanticipativity,
storage losses/ratchets/direction, producer initial ramps, generator
transitions/reserves, multiple assets, negative prices, infeasibility, CVaR
arithmetic, risk-sensitive hedging, information bounds and bad/stale contract
data.

`UPGRADE_VALIDATION.json` records 28 passed and the AMPL/reference parity test
**skipped**, because the installed licence lease could not renew when it was
written. That is no longer the case — all 29 pass. Independent HiGHS checks
are still not presented as AMPL execution.

## Design decisions

### Information and risk assumptions

Firm purchases for **all** delivery days are decided before knowing which
scenario will occur. First-day producer rates, storage flows/direction and
generator commitments also agree across scenarios. Spot purchases and
generator dispatch are recourse. From the second day onward the model assumes
the complete scenario trajectory has been revealed. **This is a two-stage
approximation, not a multistage or receding-horizon policy.**

The objective is `expected cost + risk_weight × CVaR_alpha(cost)`. CVaR is the
probability-weighted mean of the worst `1-alpha` cost mass, including
fractional probability at the cutoff. Scenario probabilities must be explicitly
supplied, positive and sum to one. **The nine upstream scenario labels include
percentile and weather stresses; their labels do not define joint
probabilities, and no distribution is inferred from them.**

The benchmark solves each scenario with perfect information and averages those
costs. It is a lower bound, not an executable policy. The difference includes
both the cost of commitment under uncertainty and any added expected cost from
risk aversion, so **it is not a pure value-of-information estimate.**

### What cannot be traded away

Residential, commercial and industrial demand cannot be curtailed to improve
cost. There is no hidden shortage and no gas-disposal slack. An infeasible
case is **rejected**, rather than turned into a successful report with unmet
load. Negative prices remain bounded by explicit purchase, production, storage
and generator capacities, and storage cannot inject and withdraw
simultaneously.

### What this is not a model of

There are no transmission flows, no minimum up/down times, no startup
trajectories within a day and no intraday chronology — **this is not a grid
unit-commitment model.** The generator reserve constraint represents committed
available headroom; it does not guarantee response-time deliverability.
Storage ratchets are supplied linear upper-envelope inequalities evaluated at
opening inventory, and their empirical curves and terminal credits must be
verified. Producer minimums/capacities must represent controllable gross
volumes, not a forecast assumed to be dispatchable, and firm contracts and
spot purchase capacities must reflect actual entitlements.

### The contract adapter, and what it refuses

The adapter consumes only `Residential`, `Commercial` and `Industrial` **daily**
rows matching the selected node, days and scenario names. It rejects missing
rows, duplicates, stale or future inputs, negative/non-finite values and
mismatched nodes or explicit units, and it records input hashes and actual
source vintages.

Balance-of-month and monthly rows are **not** added to daily rows. `Supply` is
**not** converted into producer capacity. Forecast `PowerBurn` is **not** added
to endogenous dispatch burn. `FieldUse` is retained only as a comparison
series against production-linked field consumption, with the differences
visible in the allocation report. Asset and economic inputs must be verified
independently of these forecast rows.

### Production input requirements

`production.template.json` documents the complete schema. Its example
identifiers and dates are placeholders and every numeric business input is
null. Validation requires sources for four roles — asset parameters,
economics, scenario probabilities and the gross-supply basis — each supplying
`kind`, `source`, `as_of` and `node`. Source dates must be no later than the
planning as-of date and within an explicitly selected maximum age. **That
checks declarations and date consistency; it does not independently establish
that a supplied source is true.**

| Quantity | Units and convention |
| --- | --- |
| Production, field use, purchases, storage flows | Bcf/day; each period is exactly one day |
| Inventory | Bcf; bounds and ratchet rates are asset-specific |
| Gas costs, purchases, terminal inventory credit | USD/Bcf |
| Residual gas-generation load, generator output and capacity | MW, as daily blocks; remove non-gas generation and power imports from load first |
| Generator variable operating cost | USD/MWh |
| No-load commitment cost | USD/hour |
| Generator startup cost | USD/start |
| Heat rate | MMBtu/MWh |
| Heat content | MMBtu/Bcf, supplied explicitly |
| Ramp limits | Change at each modelled daily boundary, not MW/hour |
| Storage retention | Fraction of opening inventory retained over one day |

### Remaining limits

Physical footprints, asset costs, Bloomberg prices and probability calibration
must all be reconciled before any production use. Net exports remains
excluded. Existing forecast and standalone storage models remain unchanged.

Method references: [AMPL stochastic optimization and risk measures](https://ampl.com/colab/notebooks/solving-simple-stochastic-optimization-problems-with-ampl.html),
[AMPL unit commitment example](https://ampl.com/colab/notebooks/unit-commitment-problem-with-ampl-and-python-power-grid-lib.html),
[HiGHS C API](https://ergo-code.github.io/HiGHS/stable/interfaces/c_api/).

## Dependencies

Everything from the root `requirements.txt`, and the same two packages the
parent guide names — `ampl-module-base` and `ampl-module-highs` — pointed at
by `AMPL_BINARY`, `HIGHS_LIBRARY` and `PATH`. This model shells out to the
AMPL **binary** and resolves a HiGHS **executable** on `PATH`, rather than
using the `amplpy` bindings the forecasting components use.

`joint.py`, `joint_data.py`, `joint_reference.py` and `joint_contract.py`
import nothing outside Python's standard library.

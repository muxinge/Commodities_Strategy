# Joint gas, power and storage allocation

This upgrade connects the previously separate component exercises through one physical gas balance. It is a daily, single-node mixed-integer stochastic model. The existing production forecasting code and the lead's standalone storage optimizer are preserved.

## What changed

| Part | Previous component exercises | Joint model |
| --- | --- | --- |
| Gas allocation | Each folder had its own objective | One balance allocates production, firm purchases, spot gas and storage withdrawals to fixed sector requirements, endogenous power burn and injection |
| Field use | An independent demand forecast | A verified fraction of **gross production before field use**, counted once |
| Production | No starting-state ramp constraint | Starting production, producer ramps, minima/capacities and net takeaway limits |
| Power | Independent minimum-fuel dispatch | Binary on/start/stop states, initial output, minimum stable generation, startup/shutdown ramp allowances, operating/start costs and committed capacity headroom |
| Storage | Constant rate caps and terminal equality | Multiple separate assets, inventory-dependent concave rate envelopes, injection/withdrawal efficiencies, standing loss, binary direction, terminal floor and explicit inventory credit |
| Uncertainty | Independent perfect-information scenario solves | Common firm nominations for the entire horizon, plus common first-day operational commitments; scenario-specific recourse |
| Risk | No common risk objective | Expected total system cost plus a weighted cost CVaR |
| Inputs | Component-specific formats | Complete index validation, explicit units/basis/node, provenance roles, freshness limits and a daily forecast-contract adapter |
| Reporting | Standalone decisions | Expected, tail and worst-case costs; firm nominations; daily component gas allocations and residual checks |

The gas identity, in Bcf/day, is:

```text
gross production + firm purchases + spot purchases + withdrawals
  = residential + commercial + industrial + field use + power burn + injections
```

Field use equals the supplied producer-specific fractions times gross production. Net takeaway is after that field consumption. Existing marketed STEO supply is **not** automatically interpreted as gross capacity, and its field-use forecast is not subtracted twice. Power burn is dispatched generation multiplied by each unit's heat rate and 24 hours, divided by the explicitly supplied MMBtu/Bcf heat content.

## Run

From the repository root:

```bash
# AMPL + HiGHS, with a perfect-information benchmark for comparison.
python3 pricing/optimization/joint.py --demo --benchmark

# Explicit independent HiGHS reference solve; this is not an AMPL execution.
python3 pricing/optimization/joint.py --demo --engine reference --benchmark

# Generate the full required-input template. It contains unfilled values.
python3 pricing/optimization/joint.py --write-template pricing/optimization/integrated/generated/assets.production.json

# Validate a completed, verified input file before attempting a solve.
python3 pricing/optimization/joint.py --input pricing/optimization/integrated/generated/assets.production.json --validate-only

# Supply existing demand contract CSVs, with matching node, scenarios and days.
python3 pricing/optimization/joint.py --input pricing/optimization/integrated/generated/assets.production.json --demand-contract /path/to/demand_contract.csv --benchmark

python3 -m unittest discover -s pricing/optimization -v
```

The model file is `model.mod`. The runner writes matching `.dat` and `.run` files to a separate generated directory per AMPL invocation. Generated inputs, production inputs and full decision reports are ignored by git. No license is changed by the runner. `AMPL_BINARY` and `HIGHS_LIBRARY` select installations as documented in the parent guide. Both engines impose a 30-second solver limit and request relative MIP gap `1e-9`. Limit or infeasible statuses do not produce an optimal-result report. The Python process allows an additional execution margin for AMPL startup and output handling.

Default reports are `results/run.json` and `results/run.csv`. JSON includes the complete validated decision vector, objective reconstruction, input hash, completion timestamp, assumptions and provenance. CSV gives each scenario/day's production, sector loads, field use, power burn, net storage, firm/spot purchases and gas-balance residual. These are operational allocation reports, **not** the existing nine-scenario forecast contract and not a replacement for the balance diagnostic.

## Information and risk assumptions

Firm purchases for **all** delivery days are decided before knowing which scenario will occur. First-day producer rates, storage flows/direction and generator commitments also agree across scenarios. Spot purchases and generator dispatch are recourse. From the second day onward the model assumes the complete scenario trajectory has been revealed. This is a two-stage approximation, not a multistage/receding-horizon policy.

The objective is `expected cost + risk_weight × CVaR_alpha(cost)`. CVaR is the probability-weighted mean of the worst `1-alpha` cost mass, including fractional probability at the cutoff. Scenario probabilities must be explicitly supplied, positive and sum to one. The nine upstream scenario labels include percentile and weather stresses; their labels **do not define joint probabilities**. No probability distribution is inferred from them.

The benchmark solves each scenario with perfect information and averages those costs. It is a lower bound, not an executable policy. The difference includes both the cost of commitment under uncertainty and any added expected cost from risk aversion; it is not reported as a pure value-of-information estimate for a risk-neutral optimum.

## Production data requirements

`production.template.json` documents the complete schema. Its example identifiers and dates are placeholders; every numeric business input is null. Production validation requires sources for four roles: asset parameters, economics, scenario probabilities and the gross-supply basis. Each source record supplies `kind`, `source`, `as_of` and `node`. Source dates must be no later than the planning as-of date and within an explicitly selected maximum age. This checks declarations and date consistency; it does not independently establish the truth of a supplied source.

| Quantity | Units and convention |
| --- | --- |
| Production, field use, purchases and storage flows | Bcf/day; each period is exactly one day |
| Inventory | Bcf; bounds and ratchet rates are asset-specific |
| Gas costs, purchases and terminal inventory credit | USD/Bcf |
| Residual gas-generation load, generator output and capacity | MW, as daily blocks; remove non-gas generation and power imports from load first |
| Generator variable operating cost | USD/MWh |
| No-load commitment cost | USD/hour |
| Generator startup cost | USD/start |
| Heat rate | MMBtu/MWh |
| Heat content | MMBtu/Bcf, supplied explicitly |
| Ramp limits | Change at each modeled daily boundary, not MW/hour |
| Storage retention | Fraction of opening inventory retained over one day |

Producer minimums/capacities must represent controllable gross volumes, not a forecast assumed to be dispatchable. Firm contracts and spot purchase capacities must reflect actual entitlements. The generator reserve constraint represents committed available headroom; it does not guarantee response-time deliverability. This is not a full grid unit-commitment model: there are no transmission flows, minimum up/down times, startup trajectories within a day or intraday chronology. Storage ratchets are supplied linear upper-envelope inequalities evaluated at opening inventory; their empirical curves and terminal credits must be verified.

Residential, commercial and industrial demand cannot be curtailed to improve cost. There is no hidden shortage or gas-disposal slack. An infeasible case is rejected, rather than turned into a successful report with unmet load. Negative prices remain bounded by explicit purchase, production, storage and generator capacities. Storage cannot inject and withdraw simultaneously.

## Contract adapter

The adapter consumes only `Residential`, `Commercial` and `Industrial` daily rows matching the selected node, days and scenario names. It rejects missing rows, duplicates, stale/future inputs, negative/non-finite values and mismatched nodes/explicit units. It records input hashes and actual source vintages.

Balance-of-month and monthly rows are not added to daily rows. `Supply` is not converted into producer capacity. Forecast `PowerBurn` is not added to endogenous dispatch burn. `FieldUse` is retained only as a comparison series against production-linked field consumption. Comparison differences are visible in the allocation report. Asset/economic inputs must already be verified independently of these forecast rows.

## Validation and remaining limits

All demonstration inputs are synthetic. The joint demo and independent behavior tests cover gas/electric conservation, field-use accounting, power fuel conversion, nonanticipativity, storage losses/ratchets/direction, producer initial ramps, generator transitions/reserves, multiple assets, negative prices, infeasibility, CVaR arithmetic, risk-sensitive hedging, information bounds and bad/stale contract data.

An AMPL/reference parity test runs when the installed AMPL license is available. If its short-term lease cannot renew, that test is explicitly **skipped** and the validation summary reports that limitation. Independent HiGHS checks are not presented as AMPL execution. See the parent `UPGRADE_VALIDATION.json` for the recorded results.

Net exports remains excluded. The model is a reduced local-service planning problem with controllable production, not a full Permian market-clearing or Waha price forecast. Physical footprints, asset costs, Bloomberg prices and probability calibration must be reconciled before production use. Existing forecast and standalone storage models remain unchanged.

Method references: [AMPL stochastic optimization and risk measures](https://ampl.com/colab/notebooks/solving-simple-stochastic-optimization-problems-with-ampl.html), [AMPL unit commitment example](https://ampl.com/colab/notebooks/unit-commitment-problem-with-ampl-and-python-power-grid-lib.html), and [HiGHS C API](https://ergo-code.github.io/HiGHS/stable/interfaces/c_api/).

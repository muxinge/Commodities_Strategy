# AMPL component optimization

## Joint-model upgrade

[The joint gas/power/storage model](integrated/README.md) now connects all six component roles through one gas balance. It adds production-linked field use, firm procurement under uncertainty, scenario recourse, cost CVaR, generator starts/ramps/reserves, and multi-asset storage with losses and inventory-dependent rate limits. It can import the non-overlapping daily slice of the existing demand forecast contract. Existing forecast models and the lead's standalone storage optimizer are preserved.

```bash
python3 pricing/optimization/joint.py --demo --engine reference --benchmark
python3 pricing/optimization/joint.py --demo --benchmark  # AMPL; requires a renewable license
```

This is a reduced single-node allocation model, with explicit operating/economic data requirements and no net exports. The demo is synthetic. The current upgrade passes 28 independent behavior/input tests; its AMPL parity test is skipped when the installed license lease cannot renew. [UPGRADE_VALIDATION.json](UPGRADE_VALIDATION.json) records the upgrade checks. The original component exercises remain below for compatibility.

Six component models, three separate demonstration cases per component, and one archived power replay have been solved with AMPL and HiGHS. The saved decisions were checked against all variable bounds, constraints, binary restrictions and reconstructed objective values. An independent HiGHS C API formulation produces the same 19 objective values. Nine additional economic and failure tests pass. See [VALIDATION.json](VALIDATION.json).

These are working component formulations. They are not a calibrated integrated pricing model or live trading results. There are no completed production-data runs. Net exports is excluded.

## Component map

| Component | AMPL folder | Decision and objective | Data status |
| --- | --- | --- | --- |
| Residential and commercial | `pricing/demand/residential_and_commercial/ampl` | Allocate procurement among delivery sources at minimum cost, with fixed forecast consumption | Saved base/low/high demand; hypothetical procurement terms |
| Industrial | `pricing/demand/industrial/ampl` | Minimum-cost procurement for Industrial only | Saved base/low/high demand; hypothetical procurement terms |
| Field use | `pricing/demand/field_use/ampl` | Minimum-cost procurement for Field Use only | Extracted from the original industrial source file; not added to Industrial twice |
| Power | `pricing/demand/power/ampl` | Minimize heat input while meeting residual gas-generation load | Three synthetic dispatch cases plus a replay of the archived October 28, 2026 ERCOT snapshot |
| Supply | `pricing/supply/ampl` | Maximize contribution margin within production, ramp and takeaway limits | Synthetic examples; forecasts are not treated as operating capacities |
| Net storage | `pricing/net-storage/ampl` | Maximize operating margin subject to inventory, flow, loss and terminal-stock limits | Synthetic examples; the lead's standalone `model/storage.mod` remains preserved |

The new `ampl` subfolders preserve the original source models. In particular, the new simple storage formulation does not replace or claim to reproduce the lead's `model/storage.mod`. The changes are based on locally cached dev revision `8045abc`. No original files or source models are overwritten by this addition. This demonstration layer is separate from the current nine-scenario forecasting contract; it does not change or emit the production balance contract.

## Run

From the repository root:

```bash
# Generate git-ignored inputs from the saved demand outputs and historical git snapshot.
python3 pricing/optimization/prepare.py

# Actual AMPL + HiGHS: 18 clearly labeled demonstrations.
python3 pricing/optimization/run.py --dataset demo

# Actual AMPL: archived 24-hour ERCOT replay.
python3 pricing/optimization/run.py --component power --case base --dataset archived

# Independent mathematical checks using the installed open-source HiGHS C API.
python3 pricing/optimization/run.py --dataset demo --engine reference

# Economic behavior, units, infeasibility and input-validation tests.
python3 -m unittest discover -s pricing/optimization -v
```

Each component also has `model.mod`, `.dat` inputs, one `.run` per case and `run_all_demo.run`. AMPL can run these directly with the component's `ampl` folder as its working directory. The Python runner additionally exports JSON decisions and independently checks solution feasibility.

AMPL is discovered on PATH or at `/Applications/AMPL/ampl`; set `AMPL_BINARY` for another installation. The reference checker uses `/Applications/AMPL/libhighs-ampl.1.dylib`; set `HIGHS_LIBRARY` for another compatible HiGHS shared library. The AMPL installation and reference library are external prerequisites, not bundled binaries. The runner uses Python's standard library and does not install packages or change license files.

Following the current repository data policy, generated inputs and full solution vectors are git-ignored. Synthetic model definitions, input templates, run scripts and the validation summary are tracked. The archived power inputs are reconstructed from commit `9745169` in git history; a full clone or that historical commit is required.

Outputs are stored **inside each component**, under `ampl/results/ampl/` and `ampl/results/reference/`. Every result identifies its dataset, assumptions, objective units and source hashes. For supply and storage, the minimized objective is negative contribution margin; a negative objective represents positive operating contribution margin. It excludes fixed, financing and capital costs.

`prepare.py` regenerates demonstrations from available saved sources and recreates unfilled templates. It does not overwrite completed `production_*.json` files. Existing same-named demo results and generated demo inputs are reproducible working outputs and are replaced on a repeat run.

## Real input requirements

The default runner dataset is `production`. It fails if inputs are missing; there is no automatic substitution of demonstration values.

Start with each component's `inputs/production_base.template.json` and corresponding low/high templates. Replace null values and placeholder period/asset/source identifiers with verified inputs. Record the actual source, date, geography and units in `provenance`, remove demo assumptions, and save as `production_base.json`, `production_low.json` or `production_high.json`. Costs, capacities and prices must be numeric, finite and consistently indexed. A `period|asset` key identifies a two-dimensional parameter. Identifiers must not contain `|`, tabs or newlines.

| Component | Missing verified business inputs |
| --- | --- |
| Demand sectors | Delivered quotes/costs and available capacity for each procurement source and month; contract/geographic boundaries |
| Supply | Controllable producer capacities and minimums, marginal costs, realized sale prices, ramp limits and actual takeaway allocations |
| Power | For a current run: aligned residual-load scenarios, generator availability and current heat rates; economic dispatch additionally needs fuel prices and variable operating costs |
| Net storage | Actual facility capacities, starting inventory, injection/withdrawal limits, efficiencies, costs, delivery-period prices and terminal inventory target |

Gas flows use **Bcf/day**, inventory uses **Bcf**, periods have explicit days, and gas prices/costs use **USD/Bcf**. Monthly demand volumes are daily rates multiplied by calendar days. Power uses **MW**, interval hours and **MMBtu/MWh**, so its objective is **MMBtu**. A quoted USD/MMBtu price must be multiplied by a documented MMBtu/Bcf conversion before use in a gas economic component. The model does not assume that Mcf, MMBtu and Bcf are interchangeable.

Storage prices can be negative. A binary injection mode prevents simultaneous injection and withdrawal, including at negative prices. Inventory losses are modeled on injection; the withdrawn volume is measured at the sales outlet. This convention must match the actual asset data. The terminal inventory is an equality target. Limits are pooled single-asset limits without inventory-dependent ratchets. Supply ramp limits apply between consecutive modeled periods; there is no pre-horizon production state, drilling or well-decline model.

Demand is fixed within each scenario. The optimizer cannot reduce residential consumption, industrial demand or field-use requirements merely to improve the objective. In the demonstrations it chooses how to procure that gas, not which demand forecast it prefers. Those procurement options and costs are illustrative, not verified contracts.

## Integration limits

Do not add the standalone component objectives: doing so would count gas procurement/revenue more than once. A joint allocation model needs one shared physical gas balance, common purchase/sale prices and one treatment of each asset's costs.

The source supply is Permian marketed gas, while the archived power example is ERCOT-wide. The Far West package is a different footprint. These cannot be inserted unchanged into one basin balance. Net exports cannot simply be assumed zero when calibrating a full-basin model. Skipping that component is acceptable for standalone exercises, but not for presenting a validated whole-Permian price or surplus estimate. No such integrated result is reported here.

Base, low and high cases are solved separately with perfect knowledge of each case. They are not one stochastic/nonanticipative operating policy. Storage and supply demonstration price cases are synthetic. Power's three demonstration loads are synthetic. No unsupported low/high uncertainty bounds have been attached to the archived power replay.

## Verification and publication status

- Earlier AMPL/HiGHS validation: 18 demonstration solves and one archived power solve completed optimally.
- The later adaptation to cached dev regenerated identical numeric model inputs and passed 19 independent HiGHS reruns plus nine tests. Its AMPL rerun was blocked when the short-term license lease could not renew. AMPL must renew that lease before another run.
- Every AMPL decision vector passes bounds, constraint, integrality and objective checks.
- Independent HiGHS reference objectives agree for all 19 runs.
- Archived power heat input is **3,115,486.403470034 MMBtu**, equal to the source snapshot's saved total within numeric precision.
- Maximum checked AMPL constraint violation is approximately **5.1e-11** in model units.
- Nine behavior and failure tests pass.
- No production-data optimization or current forecast was produced.
- The additions are prepared on cached dev revision `8045abc`. GitHub publication has not been verified; a normal push must succeed before they appear remotely.

References: [AMPL model/data workflow](https://book.ampl.com/notebooks/10/10_2_setting_up_and_solving_models_and_data.html), [AMPL solve status](https://dev.ampl.com/ampl/best-practices/amplpy-best-practices.html), [HiGHS C API](https://ergo-code.github.io/HiGHS/stable/interfaces/c_api/).

# AMPL component optimization

Six per-component AMPL demonstrations, plus
[`integrated/`](integrated/README.md), the joint daily allocation model that
connects them through one physical gas balance.

**These are demonstrations, not the production forecast.** Every demo economic
and operating input is synthetic, and `base`/`low`/`high` are illustrative
cases rather than estimated bounds. **`VALIDATION.json` and
`UPGRADE_VALIDATION.json` both record `production_runs: 0`: nothing here has
ever run on verified business inputs.** The nine-scenario contract the balance
actually consumes comes from each component's own `publish.py`, not from here.

## What this is

| Path | What |
| --- | --- |
| [`AMPL.md`](AMPL.md) | **One document for all six `*/ampl/` folders.** What each component optimises, how to run one, what is generated versus checked in, and the environment variables below. The six folders used to carry a README each; they differed by a component name, one sentence and one `--component` flag |
| `prepare.py` | Generates every file in those six folders: `model.mod`, the `run_*.run` scripts, `inputs/demo_*.{dat,json}` and `inputs/production_*.template.json`. All of it is gitignored, because all 49 files reproduce byte-for-byte |
| `run.py` | Solves one or all of the six. `--component`, `--case {base,low,high}`, `--dataset {demo,archived,production}`, `--engine {ampl,reference}` |
| `highs_reference.py` | An independent HiGHS C API formulation, used to check AMPL's objectives rather than to replace them |
| `joint.py`, `joint_data.py`, `joint_reference.py`, `joint_contract.py` | The joint model — see [`integrated/README.md`](integrated/README.md) |
| `test_optimization.py`, `test_joint.py` | The suite, run with `unittest` rather than pytest |
| `VALIDATION.json`, `UPGRADE_VALIDATION.json` | The recorded checks |

The six components and their `ampl/` folders are tabulated in
[`AMPL.md`](AMPL.md) rather than repeated here. They live inside the
components they belong to — `pricing/supply/ampl/`,
`pricing/net-storage/ampl/`, `pricing/demand/power/ampl/` and the three demand
folders — and the three demand ones share one model body, differing only in
their inputs.

Outputs are stored inside each component, under `ampl/results/ampl/` and
`ampl/results/reference/`, and are gitignored. Every result identifies its
dataset, assumptions, objective units and source hashes. For supply and
storage the minimised objective is negative contribution margin, so a negative
objective represents positive operating contribution margin, excluding fixed,
financing and capital costs.

## Running it

Three environment variables are needed, and the third is the one that is easy
to miss. `run.py` and `joint.py` fall back to `/Applications/AMPL/ampl`, which
does not exist here. Everything required is already installed by the root
`requirements.txt`, via `ampl-module-base` and `ampl-module-highs`. From the
repo root:

```bash
export AMPL_BINARY="$PWD/.venv/lib/python3.12/site-packages/ampl_module_base/bin/ampl"
export HIGHS_LIBRARY="$PWD/.venv/lib/python3.12/site-packages/ampl_module_highs/bin/libhighs-ampl.1.dylib"
export PATH="$PWD/.venv/lib/python3.12/site-packages/ampl_module_highs/bin:$PATH"
```

`HIGHS_LIBRARY` is the shared library the reference C API check `dlopen`s; the
AMPL binary separately shells out to a `highs` **executable** and resolves it
on `PATH`. See [`AMPL.md`](AMPL.md) for what breaks without each one.

Then, still from the repo root:

```bash
# generate the gitignored inputs, model and run scripts
.venv/bin/python pricing/optimization/prepare.py

# solve one component, or all six
.venv/bin/python pricing/optimization/run.py --component supply --dataset demo
.venv/bin/python pricing/optimization/run.py --dataset demo

# the independent HiGHS C API check of the same models
.venv/bin/python pricing/optimization/run.py --dataset demo --engine reference

# the archived 24-hour ERCOT replay -- reference engine only, see below
.venv/bin/python pricing/optimization/run.py \
    --component power --case base --dataset archived --engine reference
```

A solve prints one line per case, e.g.
`supply base demo solved -3000000.000000 USD`.

**The archived replay will not run through AMPL in this environment, and the
bundled licence is the reason.** `run.py --component power --case base
--dataset archived` exits with `BLOCKED: AMPL did not confirm an optimal
result.` Driving the same script by hand shows why: *"a demo license for AMPL
is limited to 2000 variables and 2000 constraints and objectives (after
presolve) for linear problems. You have 6792 variables, 24 constraints, and 1
objective."* The 18 demonstration solves and all 29 tests fit inside that
limit; the archived replay does not.

`--engine reference` has no such limit, because it is the HiGHS C API rather
than AMPL, and it **does** reproduce the documented figure:
`power base archived optimal 3115486.403470 MMBtu`. So the archived
measurement is reproducible here — just not through AMPL. The AMPL solve
recorded in `VALIDATION.json` was made under a licence this repo does not
carry, and activating AMPL's free Community Edition would be needed to repeat
it.

To drive AMPL directly instead, from inside a component's `ampl/` folder:
`ampl run_all_demo.run`.

**`--dataset production` is the default and it fails if inputs are missing.**
There is no automatic substitution of demonstration values; that refusal is
the point of the template files. See *Real input requirements*.

The joint model has its own commands — see
[`integrated/README.md`](integrated/README.md).

## Testing it

With the three variables above exported:

```bash
.venv/bin/python -m unittest discover -s pricing/optimization     # 29 passed
```

Under a second. `pytest` is not used here, and this suite is **not** included
in any of the `pricing/` pytest runs.

Without the variables the suite collects 18 tests and errors on 11 of them in
`dlopen` — it was the only red suite in the repo. Eleven more tests *collect*
once the solver resolves, so the 18-test run was never 18 passing: it was a
suite that could not see most of itself. With only the first two variables
set, 28 of the 29 pass and the AMPL parity test fails with
`Cannot find "highs"`.

`UPGRADE_VALIDATION.json` records 28 passed and one skipped, because the
AMPL licence lease could not renew when it was written. That is no longer the
case: the bundled licence is AMPL's free Demo tier, no registration, with
maintenance through 2027-01-31, and **all 29 pass**.

## Design decisions

### These objectives must not be added together

Adding the standalone component objectives would count gas
procurement/revenue more than once. A joint allocation model needs one shared
physical gas balance, common purchase/sale prices and one treatment of each
asset's costs — which is what [`integrated/`](integrated/README.md) is.

The source supply is Permian marketed gas while the archived power example is
ERCOT-wide, and the Far West package is a different footprint again. These
cannot be inserted unchanged into one basin balance. Net exports is excluded
entirely: skipping it is acceptable for standalone exercises, but not for
presenting a validated whole-Permian price or surplus estimate. **No such
integrated result is reported here.**

Base, low and high cases are solved separately with perfect knowledge of each
case. They are **not** one stochastic, nonanticipative operating policy.

### Demand cannot be curtailed to improve the objective

The optimizer cannot reduce residential consumption, industrial demand or
field-use requirements merely to improve cost. In the demonstrations it
chooses how to procure that gas, not which demand forecast it prefers — and
those procurement options and costs are illustrative, not verified contracts.

### Units, because this is where a gas model goes wrong

Gas flows use **Bcf/day**, inventory **Bcf**, periods have explicit days, and
gas prices/costs use **USD/Bcf**. Monthly demand volumes are daily rates
multiplied by calendar days. Power uses **MW**, interval hours and
**MMBtu/MWh**, so its objective is **MMBtu**. A quoted USD/MMBtu price must be
multiplied by a documented MMBtu/Bcf conversion before use in a gas economic
component. **The model does not assume Mcf, MMBtu and Bcf are
interchangeable.**

Storage prices can be negative. A binary injection mode prevents simultaneous
injection and withdrawal, including at negative prices. Inventory losses are
modelled on injection and the withdrawn volume is measured at the sales
outlet; this convention must match the actual asset data. The terminal
inventory is an equality target, and limits are pooled single-asset limits
without inventory-dependent ratchets. Supply ramp limits apply between
consecutive modelled periods; there is no pre-horizon production state, no
drilling and no well-decline model.

### Real input requirements

Start from each component's `inputs/production_base.template.json` and its
low/high siblings. Replace the null values and placeholder period/asset/source
identifiers with verified inputs, record the actual source, date, geography
and units in `provenance`, remove the demo assumptions, and save as
`production_base.json` / `production_low.json` / `production_high.json`. Costs,
capacities and prices must be numeric, finite and consistently indexed. A
`period|asset` key identifies a two-dimensional parameter, and identifiers must
not contain `|`, tabs or newlines.

| Component | Missing verified business inputs |
| --- | --- |
| Demand sectors | Delivered quotes/costs and available capacity for each procurement source and month; contract/geographic boundaries |
| Supply | Controllable producer capacities and minimums, marginal costs, realized sale prices, ramp limits and actual takeaway allocations |
| Power | Aligned residual-load scenarios, generator availability and current heat rates; economic dispatch additionally needs fuel prices and variable operating costs |
| Net storage | Actual facility capacities, starting inventory, injection/withdrawal limits, efficiencies, costs, delivery-period prices and terminal inventory target |

`prepare.py` regenerates demonstrations from available saved sources and
recreates unfilled templates. **It does not overwrite completed
`production_*.json` files.** Existing demo results and generated demo inputs
are reproducible working outputs and are replaced on a repeat run.

### What was verified

- 18 demonstration solves and one archived power solve completed optimally.
- Every AMPL decision vector passes bounds, constraint, integrality and
  objective checks. Maximum checked constraint violation is about **5.1e-11**
  in model units.
- An independent HiGHS C API formulation produces the same **19** objective
  values.
- Archived power heat input is **3,115,486.403470034 MMBtu**, equal to the
  source snapshot's saved total within numeric precision. Reproducible here
  through `--engine reference` only; see *Running it* for why the AMPL path is
  blocked.
- Nine economic behaviour and failure tests pass, inside the 29.
- **No production-data optimization or current forecast has been produced.**

These are working component formulations. They are not a calibrated
integrated pricing model and not live trading results.

References: [AMPL model/data workflow](https://book.ampl.com/notebooks/10/10_2_setting_up_and_solving_models_and_data.html),
[AMPL solve status](https://dev.ampl.com/ampl/best-practices/amplpy-best-practices.html),
[HiGHS C API](https://ergo-code.github.io/HiGHS/stable/interfaces/c_api/).

## Dependencies

Everything from the root `requirements.txt`. **This layer is unusual in the
repo: it needs the AMPL *binary* and the HiGHS *executable plus shared
library*, not the `amplpy` Python bindings** that `net-storage` and
`waha_netback` use. Both mechanisms are satisfied by the same two packages,
`ampl-module-base` and `ampl-module-highs`, which the root requirements
install — they just have to be pointed at by the three environment variables
above.

Beyond those, **nothing here imports a third-party Python package at all.**
`prepare.py`, `run.py`, `joint.py`, the contract adapter and
`highs_reference.py` use only the standard library — `ctypes` for the HiGHS C
API, `subprocess` for the AMPL binary, `csv`/`json` for everything else. No
pandas, no numpy. The runner installs no packages and changes no licence
files.

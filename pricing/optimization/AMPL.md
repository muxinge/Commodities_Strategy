# The per-component AMPL demonstrations

One document for all six `*/ampl/` folders. Each used to carry its own README; the six
differed by a component name, one sentence and one `--component` flag, so they are merged
here.

**These are demonstrations, not the production forecast.** Every demo economic and
operating input is synthetic, and `base`/`low`/`high` are illustrative cases rather than
estimated confidence bounds. The nine-scenario contract the balance actually consumes comes
from each component's own `publish.py`, not from here. **The six objectives below must not
be added together and called an integrated pricing model** — for that, see
[`integrated/`](integrated/README.md), which models shared gas explicitly.

## The six components and what each one optimises

| `--component` | Folder | Objective |
| --- | --- | --- |
| `supply` | `pricing/supply/ampl/` | Maximise production contribution margin, subject to producer capacity, minimum production, ramp and takeaway limits |
| `net_storage` | `pricing/net-storage/ampl/` | Maximise storage operating contribution margin, subject to inventory balance, flow and inventory limits |
| `power` | `pricing/demand/power/ampl/` | Minimise generator heat input while satisfying residual gas-generation load |
| `residential_and_commercial` | `pricing/demand/residential_and_commercial/ampl/` | Minimise delivered procurement cost while meeting combined Residential and Commercial demand |
| `industrial` | `pricing/demand/industrial/ampl/` | Minimise delivered procurement cost while meeting Industrial demand only |
| `field_use` | `pricing/demand/field_use/ampl/` | Minimise delivered procurement cost while meeting Field Use demand only |

The registry is `COMPONENTS` in [`prepare.py`](prepare.py); the three demand folders share
one model body and differ only in their inputs.

## Running one

Everything in these folders is generated, so generate it first, from the repo root:

```bash
.venv/bin/python pricing/optimization/prepare.py
```

Then solve, also from the repo root:

```bash
.venv/bin/python pricing/optimization/run.py --component supply --dataset demo
```

`--component` takes any name from the table, `--case {base,low,high}`,
`--dataset {demo,archived,production}`, `--engine {ampl,reference}`. With
`--dataset production` the runner **rejects missing inputs rather than substituting demo
numbers** — that refusal is the point of the template files.

To drive AMPL directly instead, from inside a component's `ampl/` folder:
`ampl run_all_demo.run`.

## What is generated versus what is checked in

`prepare.py` writes every file in these folders except this document: `model.mod`, the
`run_*.run` scripts, `inputs/demo_*.{dat,json}` and `inputs/production_*.template.json`.
All of it is gitignored, because all 49 files reproduce byte-for-byte from `prepare.py` and
tracking them only kept six near-identical copies of the same generated model in git.

`inputs/production_*.template.json` is the exception worth understanding: it is a required-
input template with every numeric business value set to `null`. Replace the nulls with
verified inputs, identifiers and source provenance, then save the file without `.template`
in its name. Nothing in this repo has done that — `VALIDATION.json` recorded
`production_runs: 0`.

## Prerequisites, and the environment that makes them work

These demos need an **AMPL binary and a HiGHS solver**, which is a different mechanism from
the `amplpy` bindings the rest of the project uses. `run.py` and `joint.py` fall back to
`/Applications/AMPL/ampl`, and `highs_reference.py` to
`/Applications/AMPL/libhighs-ampl.1.dylib`. Neither path exists here, and with those
defaults `python -m unittest discover -s pricing/optimization` collects 18 tests and
**errors on 11 of them** in `dlopen` — it was the only red suite in the repo.

Everything needed is already installed by the root `requirements.txt`, via
`ampl-module-base` and `ampl-module-highs`. Point the three variables at it, from the repo
root:

```bash
export AMPL_BINARY="$PWD/.venv/lib/python3.12/site-packages/ampl_module_base/bin/ampl"
export HIGHS_LIBRARY="$PWD/.venv/lib/python3.12/site-packages/ampl_module_highs/bin/libhighs-ampl.1.dylib"
export PATH="$PWD/.venv/lib/python3.12/site-packages/ampl_module_highs/bin:$PATH"
```

With those set the suite collects **29 tests and all 29 pass**. Note that eleven more tests
*collect* once the solver resolves, so the 18-test run was not 18 passing and 11 failing —
it was a suite that could not see most of itself.

**All three lines are needed, and the third is the one that is easy to miss.**
`HIGHS_LIBRARY` is the shared library the reference C API check `dlopen`s;
the AMPL binary separately shells out to a `highs` **executable** and resolves it on `PATH`.
With only the first two set, 28 of the 29 pass and `AMPLParity.
test_joint_ampl_matches_independent_formulation` fails with
`AMPL did not return an optimal joint solution. FAILED: failure; Cannot find "highs"`.

## The licence, and the one thing it will not do

The bundled licence is AMPL's free Demo tier, no registration, with maintenance through
2027-01-31. An earlier version of this note said a renewable licence was required; that was
wrong, and it contradicted `pricing/net-storage`'s own correct statement that the free tier
suffices.

It suffices for all eighteen demos and all 29 tests. **It does not suffice for the archived
ERCOT replay.** `run.py --component power --case base --dataset archived` exits `BLOCKED`,
and driving the `.run` file by hand gives the reason:

```
a demo license for AMPL is limited to 2000 variables ... You have 6792 variables
```

`--engine reference` has no such limit and reproduces the documented objective of
`3,115,486.403470` MMBtu. So the honest statement is: the free tier runs everything in this
folder except the one replay big enough to exceed it, and that replay has a working path
through the reference engine.

See [the optimization guide](README.md) for units, limitations and validation.

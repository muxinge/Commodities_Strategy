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

## Prerequisites, and the one that currently fails

These demos need an **AMPL binary and a HiGHS shared library**, which is a different
mechanism from the `amplpy` bindings the rest of the project uses. `run.py` and `joint.py`
fall back to `/Applications/AMPL/ampl`, and `highs_reference.py` to
`/Applications/AMPL/libhighs-ampl.1.dylib`. Neither path exists in this environment, so
`python -m unittest discover -s pricing/optimization` reports **11 of 18 tests erroring on
`dlopen`** — the only red suite in the repo.

Point them at the solver the project already installs:

```bash
export AMPL_BINARY="$PWD/.venv/lib/python3.12/site-packages/ampl_module_base/bin/ampl"
export HIGHS_LIBRARY="$PWD/.venv/lib/python3.12/site-packages/ampl_module_highs/bin/libhighs-ampl.1.dylib"
```

The bundled licence is AMPL's free Demo tier, no registration, with maintenance through
2027-01-31. An earlier version of this note said a renewable licence was required; that was
wrong, and it contradicted `pricing/net-storage`'s own correct statement that the free tier
suffices.

See [the optimization guide](README.md) for units, limitations and validation.

# Residential And Commercial AMPL optimization

Minimize delivered procurement cost while meeting the combined Residential and Commercial forecast.

Demand quantities come from the saved six-month source forecasts. Procurement suppliers, prices and capacities are hypothetical. Base/low/high refer to the saved demand columns.

## Files

- `model.mod`: mathematical model.
- `inputs/demo_{base,low,high}.dat` and `.json`: explicitly labeled demonstrations.
- `run_demo_{base,low,high}.run`: solve one case with AMPL/HiGHS and print decisions.
- `run_all_demo.run`: run the three demonstrations independently.
- `inputs/production_*.template.json`: required-input templates. Nulls must be replaced with verified inputs, identifiers and source provenance. Save the completed file without `.template` in its name.
- `results/ampl/`: locally generated AMPL optimal decisions, objectives and independently checked feasibility.
- `results/reference/`: separate HiGHS C API checks of the mathematical formulation.

First run `python3 pricing/optimization/prepare.py` from the repository root to generate ignored input files. From this folder, use `ampl run_all_demo.run`, or `include run_all_demo.run;` at the AMPL prompt with this folder as the working directory.

From the repository root, run `python3 pricing/optimization/run.py --component residential_and_commercial --dataset demo`. For verified business inputs, use `--dataset production`. The runner rejects missing inputs instead of silently substituting demo numbers.

See [the optimization guide](../../../optimization/README.md) for units, prerequisites, limitations and validation. These component objectives must not be added together as an integrated pricing model.

## Joint allocation upgrade

[Use the joint gas/power/storage optimizer](../../../optimization/integrated/README.md) when these components share physical gas. It includes shared gas allocation, production-linked field use, operating limits and a scenario-risk objective. This folder's original standalone exercise remains available. The joint model requires verified data for production use.

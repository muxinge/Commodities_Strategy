# Power

| Folder | Source | Contents |
| --- | --- | --- |
| `raahul/power/` | dev | Existing ERCOT and Far West power models, source data, saved outputs, tests, and the previously tracked nested `power/` version |
| `mike/gas-model/` | Mike | Complete original gas-model package, including California baseline work, Far West inputs, EIA workbooks, supply and takeaway reference scripts |
| `rashedul/ercot-power-model/` | rashedul | ERCOT power notebook, load workbook, saved forecast, and requirements |

Each contributor's package stays separate to preserve relative paths and different model versions. Run each from its own project directory using its original README. These are alternative/overlapping models, not additive power-demand forecasts. California examples are not Permian observations. The Raahul and Christian named branches contained only their README files; Raahul's existing power work was brought from dev as requested.

The supply notebook and processed supply series from rashedul are in `pricing/supply/rashedul/ercot-power-model/`. Mike's package is preserved intact for reproducibility; selected supply and capacity inputs are also exposed in their respective pricing folders and identified as copies in the source manifest.

# Residential And Commercial

Source: Mike branch, `permian_demand/`.

`source_model/permian_demand/` contains the complete original runnable joint demand model, its inputs, reports, and saved outputs. The source model is deliberately preserved without changes because these sectors share the same forecasting engine. Its original outputs include all four sectors and a Total row.

`output/sector_forecast.csv` is extracted from the original saved forecast and contains only Residential, Commercial. No new forecast was fitted. Use this sector file when assembling the pricing balance. Do not add the original joint Total to these sector rows or count the two preserved source-model copies twice.

To run the original model, change into `source_model/permian_demand/`, install its `requirements.txt`, and run `python -m permian forecast`. This regenerates the full joint forecast, not only this folder's sectors. Re-extract the desired component rows after a fresh run.

Field Use remains a separate component label within industrial for this consolidation; it is not relabeled as EIA Industrial.

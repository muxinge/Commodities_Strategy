# Net exports

Status: awaiting a dedicated net exports dataset and model. None was present in the four requested branch snapshots.

`reference_capacity_balance/` preserves Mike's Waha balance script and its inputs. Run `python waha_balance_model.py` from that directory. It estimates baseline takeaway capacity and compares production with capacity and Waha prices. Pipeline capacity and additions are not measured net exports. The script does not estimate export minus import flows, so its output must not be inserted as net exports in a pricing balance.

Required next input: dated inbound and outbound pipeline flows for a consistent Permian boundary, with units and sign conventions, plus any forecast method. Define net exports as outbound minus inbound flows once those inputs exist.

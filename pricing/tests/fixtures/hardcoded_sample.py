"""Not a module the project imports -- a specimen for the scanner test.

It holds one of each kind of module-level float the scanner has to judge:
two that stand in for a component another module publishes every month,
and two that are measured facts no component publishes. A scanner that
cannot tell these apart is either blind or noise.
"""

# Stands in for Residential + Commercial + Industrial + FieldUse + PowerBurn,
# all five of which the demand component publishes monthly. This is the
# defect: it flattened the seasonal swing the model needed to see.
LOCAL_DEMAND_BCF_D = 1.8

# Stands in for the Supply component's own high-production scenario.
PRODUCTION_SCENARIO_BCF_D = 0.80

# Measured off the NAGF Origin_Dest survey, 23 complete days. No component
# publishes pipeline capacity, so this is a fact, not a stand-in.
NAMED_LEG_CAPACITY_BCF_D = 18.653

# A cost in dollars, not a quantity in Bcf/d.
FLARE_COST_USD_MCF = 0.375

# A data-quality threshold on a vendor file: a day reporting less than this
# is a partial drop, not a real one. It is about whether to TRUST a number,
# never about what the number is, so the Supply component cannot supply it.
COMPLETE_DAY_MIN_SUPPLY_BCF_D = 15.0

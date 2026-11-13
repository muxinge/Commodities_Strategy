# Consolidation validation

- Every tracked file in Raahul, Christian, Mike, and rashedul is accounted for in SOURCE_MANIFEST.json. Generated Python bytecode is explicitly omitted.
- SHA-256 verified for all 264 copied files; source code and saved artifacts are unchanged.
- All copied Python source parses and all notebooks load as JSON.
- Each sector-only forecast has 12 rows: two components for six months. Original joint Total rows are excluded.
- Existing ERCOT power offline unit tests passed: 32 tests, run from pricing/demand/power/raahul/power with the existing project virtual environment.
- The non-power demand pytest suite could not run because pytest is absent from that environment. No new forecast or full network-dependent pipeline was executed.
- No dedicated net exports flow dataset/model was found. Capacity-balance references are labeled separately.

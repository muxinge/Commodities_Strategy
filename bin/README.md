# bin/ — the cleanup's recycle bin

Everything here was removed from the working tree during the 2026-11-24 repo cleanup
**because I judged it redundant, not because the owner named it.** Nothing here is
referenced by any live code or test. It is kept rather than deleted so the owner can audit
the call and restore anything cheaply; the original path is preserved inside each
subdirectory so provenance is obvious.

Things the owner named explicitly for deletion were deleted outright and are recoverable
from git history, not from here.

## recovered-from-waha_spread_system.zip/

`trading/waha_spread_system.zip` was a 1 MB archive sitting beside its own extracted
contents, carrying `__MACOSX/._*` resource-fork junk and the only two committed `.DS_Store`
files in the repo. Before removing it I checked what it held uniquely, and it held five
files that existed nowhere else on disk:

- `make_synthetic_data.py` (14,895 bytes) — **restored to
  `trading/waha_spread_system/make_synthetic_data.py`**, not binned. The only tracked
  counterpart was a two-line stub that raised `RuntimeError("make_synthetic_data was not
  restored")`. With the real file back, a clean clone can regenerate the seven synthetic
  input tables instead of needing them committed.
- `tests/test_system_safety.py`, `test_no_lookahead.py`, `test_worked_example.py`,
  `test_netting_and_stress.py` — kept here rather than restored. Two reasons: every one
  defines `main()` rather than `test_*`, so pytest would not collect them, and
  `test_no_lookahead.py` calls `eligible_training_rows`, which the risk/pricing integration
  deleted. Restoring them as-is would add four files that look like coverage and provide
  none.

**These four represent a real gap, not just clutter.** They are the only thing that ever
covered step05's netting and stress arithmetic, the no-lookahead rules, and the
`DATA_MODE` safety gate — all of which have zero test coverage today, which is why a
broken stop-loss and a missing slippage term both reached a final review uncaught. The book
now holds real trades. Converting these four to pytest and fixing the one deleted reference
is worth doing deliberately.

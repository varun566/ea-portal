# Resume numbers

Written by `make bench` on 2026-12-16 15:41 EST. Use a claim only as measured here.

| Claim | Target | Measured | Proof |
|---|---|---|---|
| Role-based permission levels | 4 | 4 | `tests/test_permissions.py` |
| Synthetic applications | 300 | 300 | `results/benchmarks.json` |
| Seeded gaps caught | 40 of 40 | 40 of 40, 0 false positives | `results/BENCHMARKS.md` |
| Students emailed a reminder | all with gaps | 40 | `tests/test_check_risk_command.py` |
| pytest cases, whole project | 25 | 203 | `pytest` |
| pytest cases, ledger only | not set | 28 | `tests/test_ledger.py`, `tests/test_ledger_property.py` |
| Exact student balances | 300 of 300 | 300 of 300 | `results/benchmarks.json` |
| First-time users tested | 5 | **pending** (no test has been run yet) | `docs/usability_results.md` |
| Synced to a real Google Sheet | yes | **pending** until the human step is done; tested only against a mock so far | `HUMAN_STEPS.md` |

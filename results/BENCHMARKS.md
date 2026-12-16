# Benchmarks

Measured 2026-12-16 15:41 EST by `make bench`. Raw values: `benchmarks.json`.

| Measure | 300 applications | 3000 applications |
|---|---|---|
| Planted gaps | 40 | 400 |
| Gaps caught (true positives) | 40 | 400 |
| False positives | 0 | 0 |
| Gaps missed (false negatives) | 0 | 0 |
| Emails, first run | 40 | 400 |
| Emails, 5 repeat runs the same day | 0 | 0 |
| First run, median seconds | 0.032 | 0.336 |
| Repeat run, median seconds | 0.029 | 0.325 |
| Queries, first run | 13 | 13 |
| Queries, repeat run | 10 | 10 |
| Ledger entries | 648 | 6405 |
| Balances that differ from a plain Python recount | 0 | 0 |

| Tests | Value |
|---|---|
| Passing tests | 203 |
| Ledger test cases | 28 |
| Random ledger sequences (Hypothesis) | 200 |
| Coverage of `abroad` | 97.7% |

## How to read this

- The gaps are synthetic and planted by `seed_demo`. A perfect score shows the rules are implemented correctly, not how the check would do on messy real records.
- `check_risk` never reads the list of planted gaps. Only the scorer does.
- Times are medians of 5 runs with an in-memory mailbox, so they leave out SMTP delivery time.
- The query count staying flat from 300 to 3000 applications shows there is no N+1 problem.

## Machine

- os: Darwin 27.2.0 arm64
- cpu: Apple M4 Pro
- cores: 14
- python: 3.12.16
- django: 5.2.20
- postgres: 16.16 (Debian 16.16-1.pgdg13+1)

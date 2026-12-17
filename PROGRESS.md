# Progress

| Phase | Status | Tests | Lint |
|---|---|---|---|
| 1. Setup | done | 2 passed | clean |
| 2. Data model | done | 18 passed | clean |
| 3. Workflow, forms, permissions, pages | done | 140 passed | clean |
| 4. Seed data, risk check, reminders | done | 169 passed | clean |
| 5. Ledger tests, Sheets sync | done | 203 passed | clean |
| 6. Docs, benchmarks, CI, README | done | 203 passed, 97.7% coverage | clean |
| Final check from a fresh clone | done | 203 passed, 97.7% coverage | clean |

## Open issues
- The usability test has not been run, so the "5 first-time users" claim is pending.

## Next step
The steps in `HUMAN_STEPS.md`.

## Decisions
Where the spec was silent or ambiguous, the simplest option that satisfies it was chosen.

1. **Postgres is published on host port 5434, not 5432.** 5432 and 5433 were already in use on the
   development machine. Override with `DB_PORT` (and `DATABASE_URL`).
2. **MailHog runs as `linux/amd64`** because it has no arm64 image.
3. **Added `InsuranceCertificate.uploaded_at`.** The "unverified for 7 days" rule needs it and the
   spec's field list omits it.
4. **An application can have several certificates; the latest upload counts.** Earlier ones stay as
   history. A new upload starts unverified.
5. **A certificate that starts too late is also reported as `coi_ends_early`.** The spec has no kind
   for it, and ignoring it would miss a real coverage gap. The flag text says which end is short.
6. **Django admin follows the four roles**, not per-user permissions. Programs and questionnaires are
   editable by EA Admins; every other model is listed read-only. Creating users and assigning roles
   needs a superuser, so an EA Admin cannot give themselves more access.
7. **The Postgres trigger blocks UPDATE and DELETE, as specified, but not TRUNCATE.** Only the table
   owner can truncate; `seed_demo --reset` uses that, and only when `DEBUG=1`.
8. **Advisors cannot see ledgers (per 6.1) or certificate files.** They see whether one is on file.
9. **Only the student can withdraw an application**, which is how the 6.1 table reads. Staff who need
   an application withdrawn ask the student to do it.
10. **Advisor recommendations are stored in `AuditLog`.** 6.1 says "recommend only" but defines no
    model. The recommendation never changes the status.
11. **Answers to an older questionnaire version still count as complete.** Otherwise one edit would
    flag every student overnight.
12. **Answers lock once review starts, unless something is missing.** "Return to student for changes"
    unlocks them. Insurance can be replaced at any time while the application is open.
13. **A certificate can be verified only if it is the latest one and covers the whole trip.**
14. **Added an "assign advisor" form for EA Admins.** A student-started application has no advisor, so
    without it no advisor would ever see it.
15. **Added `abroad/forms.py`, `templatetags/money.py`, and a stylesheet**, which the layout omits.
16. **`seed_demo` refuses to overwrite data.** Use `--reset` (or `make reseed`). It runs only when
    `DEBUG=1`, because the demo accounts share a published password.
17. **Seeded applications are written directly in their status**, not walked through the workflow,
    because an application with a planted gap could not pass the submit check.
18. **A reminder lists only the flags that are due** (never reminded, or 3 or more days ago), so the
    3-day limit holds for each flag. Days are compared by date.
19. **A flag that closes and reopens keeps its last reminder date**, so closing one by hand does not
    trigger an early email.
20. **"Within 7 days" means a certificate is flagged on day 8.** Students are told about unverified
    certificates, as the spec asks, with a note that they need not act.
21. **If an email fails, the others still go out**, that student is retried the next night, and the
    command exits with an error so cron or systemd can report it.

Manual check in phase 4: 40 reminder emails were delivered to MailHog, and the second run sent none.
22. **The sheet has an extra "Adjustments" column.** Without it, rows with an adjustment would not add
    up to the balance shown.
23. **If Google credentials exist but the sync fails, the command reports an error** instead of quietly
    writing a CSV. The CSV fallback is only for when Google is not set up.
24. **`post_entry()` locks the application row.** Otherwise two refunds posted at once could both use
    the same credit. Checked by removing the lock and watching the test fail.
25. **Benchmarks run in a temporary database** with an in-memory mailbox, so they do not touch demo data.
26. **Screenshots of the demo data are already included.** The spec leaves this to a person, but these show
    only synthetic data. The Google Sheet screenshot was added after the real sync.

Measurement bugs found in phase 6: the first benchmark reported 0 queries at 3,000 applications (Django's
query log had overflowed) and 0 Hypothesis examples (wrong parsing). Both were fixed in `scripts/bench.py`
and everything was measured again.

Human steps done on 2026-12-16: the repository was published and CI passed on GitHub (203 tests), and
`sync_sheets` wrote 300 balances to a real Google Sheet. Reading the sheet back showed all 300 rows matching
the database. That run also showed that a Google "API not enabled" error was reported with no reason, because
gspread wraps it in an empty `PermissionError`. `sync_sheets` now prints Google's own message.

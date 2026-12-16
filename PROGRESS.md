# Progress

| Phase | Status | Tests | Lint |
|---|---|---|---|
| 1. Setup | done | 2 passed | clean |

## Open issues
- None.

## Next step
Phase 2: data model, roles, ledger.

## Decisions
Where the spec was silent or ambiguous, the simplest option that satisfies it was chosen.

1. **Postgres is published on host port 5434, not 5432.** 5432 and 5433 were already in use on the
   development machine. Override with `DB_PORT` (and `DATABASE_URL`).
2. **MailHog runs as `linux/amd64`** because it has no arm64 image.

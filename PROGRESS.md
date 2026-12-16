# Progress

| Phase | Status | Tests | Lint |
|---|---|---|---|
| 1. Setup | done | 2 passed | clean |
| 2. Data model | done | 18 passed | clean |

## Open issues
- None.

## Next step
Phase 3: workflow, dynamic forms, permissions, pages.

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

# Education Abroad Portal

A Django and PostgreSQL portal for managing student travel: applications, questionnaires, insurance, risk
checks, and program balances.

Education abroad offices often track this in email and spreadsheets, so a missing insurance certificate or
an unanswered form is found late. This portal keeps it in one place, checks every application each night,
and reminds students before they travel.

> **All data is synthetic.** Names come from Faker, emails use `example.edu`, and the policies and payments
> are invented. This is a portfolio project and is not connected to any university.

![Staff dashboard](docs/images/staff-dashboard.png)

## What it does

- Staff change programs and questionnaires without code. Each edit to a questionnaire is a new version, so
  old answers keep their original questions.
- Applications move through a fixed workflow, and every change is logged.
- A nightly job flags missing or short insurance and incomplete questionnaires, then emails students no more
  than once every 3 days about the same problem.
- Fees, payments, scholarships, and refunds go into an append-only ledger in integer cents.
- Balances sync to Google Sheets, or to a CSV if Google is not set up.

| | |
|---|---|
| ![Student application](docs/images/student-application.png) | ![Risk flags](docs/images/risk-flags.png) |

The balances sheet, synced from the demo data (names are left out on purpose):

![Google Sheet with synced balances](docs/images/google-sheet.png)

## Quick start

You need Docker, Python 3.12, and make.

```bash
make up migrate seed run
```

Open http://localhost:8000. Reminder emails appear at http://localhost:8025 after `make risk`.

| Account | Role |
|---|---|
| `admin` | EA Admin |
| `risk` | Risk Officer |
| `advisor1` to `advisor5` | Advisor |
| `student0001` to `student0300` | Student |

The password for all of them is `demo-only-password`. `seed_demo` runs only when `DEBUG=1`.

| Command | What it does |
|---|---|
| `make risk` | Run the risk check now |
| `make sheets` | Sync balances to Google Sheets or CSV |
| `make test`, `make lint` | Tests and linter |
| `make bench` | Measure everything in `results/` |
| `make reseed` | Replace the demo data |

Postgres uses host port 5434, so it does not clash with one already on 5432.

## Roles

| Capability | Student | Advisor | EA Admin | Risk Officer |
|---|---|---|---|---|
| See applications | own | assigned advisees | all | all |
| Submit or withdraw | own | | | |
| Move workflow status | | recommend only | yes | |
| Configure programs and questionnaires | | | yes | |
| Verify insurance, resolve flags | | | | yes |
| Post ledger entries | | | yes | |
| View ledger | own | | yes | read only |

Opening someone else's application returns 404, not 403, so the response does not confirm it exists.

## Workflow

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Submitted: student, when everything is complete
    Submitted --> UnderReview: EA Admin
    UnderReview --> Approved: EA Admin
    UnderReview --> Submitted: returned for changes
    Approved --> Completed: EA Admin
    Draft --> Withdrawn: student
    Submitted --> Withdrawn: student
    UnderReview --> Withdrawn: student
    Approved --> Withdrawn: student
```

## Ledger

```
balance = FEE + REFUND + ADJUSTMENT_UP - DEPOSIT - SCHOLARSHIP - ADJUSTMENT_DOWN
```

Positive means the student owes money. Negative means a credit owed to the student. A refund pays out a
credit, so it moves the balance up toward zero and can never be larger than the credit. Entries cannot be
edited or deleted, in Django or directly in Postgres. See the [data model](docs/data_model.md).

## Results

From `make bench` on an Apple M4 Pro. Details: [BENCHMARKS.md](results/BENCHMARKS.md).

| Measure | 300 applications | 3,000 applications |
|---|---|---|
| Planted gaps caught | 40 of 40 | 400 of 400 |
| False positives | 0 | 0 |
| Nightly check, median | 0.035 s | 0.329 s |
| Database queries | 13 | 13 |
| Balances that differ from a recount | 0 | 0 |

The gaps are planted by the seed command, and the check never reads the list of them. A perfect score shows
the rules are implemented correctly on clean synthetic data. It does not predict accuracy on real records.

## Schedule the nightly check

Cron:

```
0 2 * * * cd /srv/ea-portal && .venv/bin/python manage.py check_risk >> /var/log/ea-risk.log 2>&1
```

Or a systemd timer, which also runs a job missed while the server was off:

```ini
# /etc/systemd/system/ea-risk.service
[Service]
Type=oneshot
WorkingDirectory=/srv/ea-portal
ExecStart=/srv/ea-portal/.venv/bin/python manage.py check_risk

# /etc/systemd/system/ea-risk.timer
[Timer]
OnCalendar=*-*-* 02:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

Enable it with `systemctl enable --now ea-risk.timer`.

## Documentation

- [Staff guide](docs/staff_sop.md) and [student guide](docs/student_user_guide.md)
- [Data model](docs/data_model.md)
- [Usability test protocol](docs/usability_test_protocol.md)
- [Progress and design decisions](PROGRESS.md)

## Not done yet

- The usability test has not been run.
- Next: campus single sign-on, a form builder so staff do not edit JSON, and an email when an application is
  returned for changes.
- Before production: a real web server, HTTPS, private file storage, and virus scanning for uploads.

[HUMAN_STEPS.md](HUMAN_STEPS.md) lists the steps that need a person.

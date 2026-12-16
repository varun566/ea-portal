"""Copies balances to a Google Sheet, or to a CSV file when there are no credentials.

The sheet is a read-only copy for staff. The database stays the source of truth, so each
sync rewrites the whole worksheet instead of trying to merge.
"""

import csv

import gspread
from django.conf import settings
from django.db.models import Max
from django.utils import timezone

from .ledger import SIGN, Kind, format_cents
from .models import Application, LedgerEntry

WORKSHEET = "Balances"
HEADER = [
    "Application ID", "Student", "Program", "Fees", "Payments", "Scholarships",
    "Refunds", "Adjustments", "Balance", "Last updated",
]


def safe_text(value):
    """Stops spreadsheet programs from running text such as "=IMPORTXML(...)" as a formula."""
    return f"'{value}" if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def build_rows():
    """Header plus one row per application. Two queries, however many applications."""
    totals = {}
    entries = LedgerEntry.objects.order_by().values_list("application_id", "kind", "amount_cents")
    for application_id, kind, cents in entries.iterator():
        by_kind = totals.setdefault(application_id, dict.fromkeys(Kind.values, 0))
        by_kind[kind] += cents

    rows = [HEADER]
    applications = (
        Application.objects.select_related("program")
        .annotate(last_entry=Max("ledger_entries__created_at"))
        .order_by("pk")
    )
    for application in applications:
        sums = totals.get(application.pk, dict.fromkeys(Kind.values, 0))
        updated = max(filter(None, [application.updated_at, application.last_entry]))
        rows.append(
            [
                str(application.pk),
                # Anonymized: names and emails never leave the portal.
                f"Student {application.student_id}",
                safe_text(application.program.name),
                format_cents(sums[Kind.FEE]),
                format_cents(sums[Kind.DEPOSIT]),
                format_cents(sums[Kind.SCHOLARSHIP]),
                format_cents(sums[Kind.REFUND]),
                format_cents(sums[Kind.ADJUSTMENT_UP] - sums[Kind.ADJUSTMENT_DOWN]),
                format_cents(sum(SIGN[kind] * cents for kind, cents in sums.items())),
                timezone.localtime(updated).strftime("%Y-%m-%d %H:%M"),
            ]
        )
    return rows


def has_credentials(sheet_id):
    return bool(sheet_id) and settings.GOOGLE_SA_FILE.is_file()


def push_to_sheet(rows, sheet_id):
    client = gspread.service_account(filename=str(settings.GOOGLE_SA_FILE))
    worksheet = client.open_by_key(sheet_id).worksheet(WORKSHEET)
    if worksheet.row_count < len(rows):
        worksheet.resize(rows=len(rows))
    worksheet.clear()
    # USER_ENTERED makes Sheets store "12.50" as a number, so staff can sum a column.
    worksheet.update(rows, "A1", value_input_option="USER_ENTERED")


def write_csv(rows):
    settings.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = settings.RESULTS_DIR / "balances.csv"
    with open(path, "w", newline="") as file:
        csv.writer(file, lineterminator="\n").writerows(rows)
    return path

"""Copies every balance to Google Sheets, or to results/balances.csv."""

import gspread
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from google.auth.exceptions import GoogleAuthError
from requests import RequestException

from abroad import sheets


class Command(BaseCommand):
    help = "Rewrites the Balances worksheet. Writes a CSV if Google is not set up."

    def add_arguments(self, parser):
        parser.add_argument("--sheet-id", help="Overrides BALANCE_SHEET_ID from .env.")
        parser.add_argument("--csv-only", action="store_true")

    def handle(self, *args, sheet_id, csv_only, **options):
        sheet_id = sheet_id or settings.BALANCE_SHEET_ID
        rows = sheets.build_rows()
        count = len(rows) - 1
        if csv_only or not sheets.has_credentials(sheet_id):
            path = sheets.write_csv(rows)
            reason = "" if csv_only else " (Google Sheets is not set up)"
            self.stdout.write(f"Wrote {count} balances to {path}{reason}")
            return
        try:
            sheets.push_to_sheet(rows, sheet_id)
        except (gspread.exceptions.GSpreadException, GoogleAuthError, RequestException,
                PermissionError, ValueError) as error:
            # Credentials exist but the sync failed. Say so instead of hiding it behind a CSV.
            # gspread wraps a refusal in an empty PermissionError; the reason is its cause.
            reason = str(error) or str(error.__cause__ or type(error).__name__)
            raise CommandError(
                f"Google Sheets sync failed: {reason}\n"
                "Check that the Google Sheets API is enabled and that the sheet is shared with "
                "the service account as Editor."
            ) from error
        self.stdout.write(f"Synced {count} balances to the {sheets.WORKSHEET} worksheet.")

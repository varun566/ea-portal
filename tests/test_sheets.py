import csv
from unittest.mock import MagicMock, patch

import gspread
import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from abroad.ledger import post_entry
from abroad.sheets import HEADER, build_rows

from .factories import ApplicationFactory, ProgramFactory, make_admin, make_student

pytestmark = pytest.mark.django_db


@pytest.fixture
def expected_rows():
    """Two applications and the exact rows that must be produced for them."""
    admin = make_admin()
    student = make_student(first_name="Private", last_name="Person")
    busy = ApplicationFactory(student=student, program=ProgramFactory(name="=HYPERLINK(1)"))
    for kind, cents in [
        ("FEE", 125_000), ("SCHOLARSHIP", 25_000), ("DEPOSIT", 110_005), ("REFUND", 10_000),
        ("ADJUSTMENT_UP", 100), ("ADJUSTMENT_DOWN", 300),
    ]:
        post_entry(busy, kind, cents, admin, "x")
    empty = ApplicationFactory()

    def stamp(moment):
        return timezone.localtime(moment).strftime("%Y-%m-%d %H:%M")

    return [
        HEADER,
        [str(busy.pk), f"Student {student.pk}", "'=HYPERLINK(1)", "1250.00", "1100.05", "250.00",
         "100.00", "-2.00", "-2.05", stamp(busy.ledger_entries.last().created_at)],
        [str(empty.pk), f"Student {empty.student_id}", "Coastal Field Study", "0.00", "0.00",
         "0.00", "0.00", "0.00", "0.00", stamp(empty.updated_at)],
    ]


@pytest.fixture
def credentials(settings, tmp_path):
    settings.GOOGLE_SA_FILE = tmp_path / "service_account.json"
    settings.GOOGLE_SA_FILE.write_text("{}")
    settings.BALANCE_SHEET_ID = "sheet-from-env"


@pytest.fixture
def google():
    with patch("abroad.sheets.gspread.service_account") as service_account:
        worksheet = MagicMock(row_count=1000)
        client = service_account.return_value
        client.open_by_key.return_value.worksheet.return_value = worksheet
        yield client, worksheet


def test_rows_are_exact_and_anonymous(expected_rows):
    rows = build_rows()
    assert rows == expected_rows
    assert "Private" not in str(rows) and "example.edu" not in str(rows)


def test_sync_clears_then_rewrites_the_balances_sheet(expected_rows, credentials, google):
    client, worksheet = google
    call_command("sync_sheets")
    client.open_by_key.assert_called_once_with("sheet-from-env")
    client.open_by_key.return_value.worksheet.assert_called_once_with("Balances")
    assert [call[0] for call in worksheet.method_calls] == ["clear", "update"]
    worksheet.update.assert_called_once_with(
        expected_rows, "A1", value_input_option="USER_ENTERED"
    )


def test_small_worksheet_is_enlarged_first(expected_rows, credentials, google):
    _, worksheet = google
    worksheet.row_count = 1
    call_command("sync_sheets", sheet_id="another")
    google[0].open_by_key.assert_called_once_with("another")
    assert [call[0] for call in worksheet.method_calls] == ["resize", "clear", "update"]


def read_csv(settings):
    with open(settings.RESULTS_DIR / "balances.csv", newline="") as file:
        return list(csv.reader(file))


def test_csv_fallback_without_credentials(expected_rows, settings, google):
    call_command("sync_sheets")
    assert read_csv(settings) == expected_rows
    google[0].open_by_key.assert_not_called()


def test_csv_only_ignores_credentials(expected_rows, settings, credentials, google):
    call_command("sync_sheets", csv_only=True)
    assert read_csv(settings) == expected_rows
    google[0].open_by_key.assert_not_called()


def test_google_failure_is_reported_not_hidden(expected_rows, settings, credentials, google):
    google[0].open_by_key.side_effect = gspread.exceptions.SpreadsheetNotFound("no such sheet")
    with pytest.raises(CommandError, match="sync failed"):
        call_command("sync_sheets")
    assert not (settings.RESULTS_DIR / "balances.csv").exists()


def test_google_refusal_shows_the_real_reason(credentials, google):
    """gspread raises an empty PermissionError and keeps Google's message as the cause."""
    refusal = PermissionError()
    refusal.__cause__ = RuntimeError("Google Sheets API has not been used in this project")
    google[0].open_by_key.side_effect = refusal
    with pytest.raises(CommandError, match="API has not been used"):
        call_command("sync_sheets")

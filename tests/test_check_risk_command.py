import csv
import json
from datetime import timedelta
from smtplib import SMTPRecipientsRefused
from unittest.mock import patch

import pytest
from django.core import mail
from django.core.mail import EmailMessage
from django.core.management import CommandError, call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from abroad.ledger import with_balance
from abroad.models import (
    Application,
    AuditLog,
    InsuranceCertificate,
    LedgerEntry,
    Program,
    QuestionnaireResponse,
    RiskFlag,
)

from .factories import ApplicationFactory, CertificateFactory, make_officer, make_student

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded(db):
    call_command("seed_demo", verbosity=0)


def check(days=0, **options):
    call_command("check_risk", today=timezone.localdate() + timedelta(days=days), **options)


def open_flags():
    return set(
        RiskFlag.objects.filter(resolved_at__isnull=True).values_list("application_id", "kind")
    )


def read_key(settings):
    with open(settings.RESULTS_DIR / "seeded_gaps.csv") as file:
        return {(int(row["app_id"]), row["kind"]) for row in csv.DictReader(file)}


# --- Seeded data ---


def test_seed_creates_what_the_spec_asks_for(seeded, settings):
    key = read_key(settings)
    assert Application.objects.count() == 300 and Program.objects.count() == 12
    assert set(Application.objects.values_list("status", flat=True)) == {
        "submitted", "under_review", "approved",
    }
    assert len({app_id for app_id, _ in key}) == len(key) == 40
    counts = {kind: sum(1 for _, k in key if k == kind) for _, kind in key}
    assert counts == {"missing_coi": 15, "coi_ends_early": 10, "questionnaire_incomplete": 15}
    assert set(LedgerEntry.objects.values_list("kind", flat=True)) == {
        "FEE", "DEPOSIT", "SCHOLARSHIP", "REFUND",
    }
    latest = max(Program.objects.values_list("end_date", flat=True))
    assert latest <= timezone.localdate() + timedelta(days=365)


def test_seed_is_deterministic_and_never_overwrites_silently(seeded, settings):
    def snapshot():
        return (
            read_key(settings),
            list(LedgerEntry.objects.values_list("application_id", "kind", "amount_cents")),
            list(Application.objects.values_list("pk", "student__last_name", "status")),
        )

    def reseed():
        # Pytest wraps the test in one transaction, so foreign key checks are still pending
        # here. Postgres will not TRUNCATE until they run; in real use each seed commits.
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        call_command("seed_demo", reset=True, verbosity=0)
        return snapshot()

    with pytest.raises(CommandError, match="already has data"):
        call_command("seed_demo")
    first = reseed()  # restarts IDs at 1, so the next run can match exactly
    assert reseed() == first


def test_seed_refuses_to_run_outside_development(settings):
    settings.ALLOW_DEMO_DATA = False
    with pytest.raises(CommandError, match="DEBUG"):
        call_command("seed_demo")


def test_seeded_balances_match_a_plain_python_recount(seeded):
    expected = dict.fromkeys(Application.objects.values_list("pk", flat=True), 0)
    entries = LedgerEntry.objects.values_list("application_id", "kind", "amount_cents")
    for app_id, kind, cents in entries:
        expected[app_id] += cents if kind in ("FEE", "REFUND", "ADJUSTMENT_UP") else -cents
    actual = dict(with_balance(Application.objects.all()).values_list("pk", "balance_cents"))
    assert len(actual) == 300 and actual == expected


def test_flags_match_the_planted_gaps_without_reading_the_key(seeded, settings):
    key = read_key(settings)
    (settings.RESULTS_DIR / "seeded_gaps.csv").unlink()  # detection cannot depend on it
    check()
    assert open_flags() == key
    assert len(mail.outbox) == 40
    summary = json.loads((settings.RESULTS_DIR / "check_risk_last_run.json").read_text())
    assert (summary["checked"], summary["flagged"], summary["emailed"]) == (300, 40, 40)


def test_second_run_same_day_sends_nothing(seeded):
    check()
    mail.outbox.clear()
    check()
    assert mail.outbox == [] and len(open_flags()) == 40
    assert RiskFlag.objects.count() == 40


def test_dry_run_changes_nothing(seeded, settings):
    check(dry_run=True)
    assert not RiskFlag.objects.exists() and mail.outbox == []
    assert not AuditLog.objects.filter(action="flag_resolved").exists()
    assert not (settings.RESULTS_DIR / "check_risk_last_run.json").exists()


def test_query_count_does_not_grow_with_applications(seeded):
    def queries():
        with CaptureQueriesContext(connection) as captured:
            check(dry_run=True)
        return len(captured)

    with_300 = queries()
    keep = list(Application.objects.values_list("pk", flat=True)[:100])
    Application.objects.exclude(pk__in=keep).update(status="withdrawn")
    assert queries() == with_300 <= 10


# --- Small cases ---


@pytest.fixture
def app_without_coi(db):
    return ApplicationFactory(status="submitted")


def test_reminder_repeats_after_3_days_not_before(app_without_coi):
    sent = []
    for day in range(7):
        check(days=day)
        sent.append(len(mail.outbox))
        mail.outbox.clear()
    assert sent == [1, 0, 0, 1, 0, 0, 1]


def test_one_email_per_student_lists_every_gap():
    student = make_student(first_name="Sam")
    for _ in range(2):
        ApplicationFactory(status="submitted", student=student)
    check()
    (message,) = mail.outbox
    assert message.to == [student.email]
    assert message.body.count("Insurance certificate missing") == 2


def test_fixing_a_gap_resolves_its_flag_and_is_audited(app_without_coi):
    check()
    CertificateFactory(
        application=app_without_coi, verified_by=make_officer(), verified_at=timezone.now()
    )
    check(days=1)
    assert open_flags() == set()
    flag = RiskFlag.objects.get()
    log = AuditLog.objects.get(action="flag_resolved")
    assert flag.resolved_at and log.actor is None and log.object_id == flag.pk


def test_withdrawing_closes_the_flag(app_without_coi):
    check()
    Application.objects.update(status="withdrawn")
    check(days=1)
    assert open_flags() == set()


def test_flag_closed_by_hand_reopens_without_an_extra_email(app_without_coi):
    check()
    RiskFlag.objects.update(resolved_at=timezone.now())
    mail.outbox.clear()
    check(days=1)
    assert open_flags() == {(app_without_coi.pk, "missing_coi")} and mail.outbox == []
    check(days=3)
    assert len(mail.outbox) == 1


def test_one_failed_email_does_not_stop_the_others_and_is_retried():
    bad, good = (ApplicationFactory(status="submitted") for _ in range(2))
    real_send = EmailMessage.send

    def flaky(message, **kwargs):
        if message.to == [bad.student.email]:
            raise SMTPRecipientsRefused({})
        return real_send(message, **kwargs)

    with patch.object(EmailMessage, "send", flaky), pytest.raises(CommandError, match="1 rem"):
        check()
    assert [m.to for m in mail.outbox] == [[good.student.email]]
    assert len(open_flags()) == 2
    mail.outbox.clear()
    check()
    assert [m.to for m in mail.outbox] == [[bad.student.email]]


def test_today_option_is_parsed_from_the_command_line(app_without_coi, capsys):
    call_command("check_risk", "--today", "2020-01-01", "--dry-run")
    assert "date=2020-01-01" in capsys.readouterr().out


def test_seeded_gap_is_fixed_end_to_end(seeded):
    check()
    flag = RiskFlag.objects.filter(kind="coi_ends_early").first()
    InsuranceCertificate.objects.filter(application=flag.application).update(
        coverage_end=flag.application.program.end_date
    )
    check()
    assert len(open_flags()) == 39
    assert (flag.application_id, flag.kind) not in open_flags()
    assert QuestionnaireResponse.objects.count() == 300 * 3 - 15

import threading

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.utils import DatabaseError

from abroad.ledger import LedgerError, balance, format_cents, post_entry, with_balance
from abroad.models import AppendOnlyError, Application, AuditLog, LedgerEntry
from abroad.templatetags.money import balance_label, dollars

from .factories import ApplicationFactory, make_admin

pytestmark = pytest.mark.django_db


@pytest.fixture
def app():
    return ApplicationFactory()


@pytest.fixture
def admin():
    return make_admin()


@pytest.fixture
def post(app, admin):
    """post("FEE", 100, "DEPOSIT", 40) posts both entries and returns the balance."""

    def run(*pairs):
        for kind, cents in zip(pairs[::2], pairs[1::2], strict=True):
            post_entry(app, kind, cents, admin, "test entry")
        return balance(app)

    return run


def test_no_entries_is_zero(app):
    assert balance(app) == 0


def test_fee_only(post):
    assert post("FEE", 125_000) == 125_000


def test_fee_plus_full_deposit_is_zero(post):
    assert post("FEE", 125_000, "DEPOSIT", 125_000) == 0


def test_partial_payments_are_exact_to_the_cent(post):
    assert post("FEE", 10_000, "DEPOSIT", 3_333, "DEPOSIT", 3_333, "DEPOSIT", 3_333) == 1


def test_scholarship_larger_than_fee_gives_a_credit(post):
    assert post("FEE", 100_000, "SCHOLARSHIP", 130_000) == -30_000


def test_refund_of_full_credit_returns_to_zero(post):
    assert post("FEE", 100_000, "DEPOSIT", 130_000, "REFUND", 30_000) == 0


def test_partial_refund_leaves_the_rest_as_credit(post):
    assert post("FEE", 100_000, "DEPOSIT", 130_000, "REFUND", 10_000) == -20_000


@pytest.mark.parametrize(
    "setup,refund",
    [
        (("FEE", 100, "DEPOSIT", 150), 51),
        (("FEE", 100), 1),
        (("FEE", 100, "DEPOSIT", 100), 1),
        ((), 1),
    ],
    ids=["larger than credit", "positive balance", "zero balance", "no entries"],
)
def test_refund_without_enough_credit_is_rejected(post, setup, refund):
    before = post(*setup)
    count, audits = LedgerEntry.objects.count(), AuditLog.objects.count()
    with pytest.raises(LedgerError, match="credit"):
        post("REFUND", refund)
    assert post() == before
    assert (LedgerEntry.objects.count(), AuditLog.objects.count()) == (count, audits)


def test_adjustments_fix_a_mistake_both_ways(post):
    assert post("FEE", 10_000, "ADJUSTMENT_DOWN", 2_500) == 7_500
    assert post("ADJUSTMENT_UP", 500) == 8_000


@pytest.mark.parametrize("amount", [0, -1, 1.5, 10.0, "100", True, None, 2_147_483_648])
def test_amount_must_be_positive_whole_cents(app, admin, amount):
    with pytest.raises(LedgerError):
        post_entry(app, "FEE", amount, admin, "x")
    assert not LedgerEntry.objects.exists()


def test_kind_memo_and_role_are_required(app, admin):
    with pytest.raises(LedgerError, match="kind"):
        post_entry(app, "GIFT", 100, admin, "x")
    with pytest.raises(LedgerError, match="memo"):
        post_entry(app, "FEE", 100, admin, "   ")
    with pytest.raises(PermissionDenied):
        post_entry(app, "FEE", 100, app.student, "x")
    assert not LedgerEntry.objects.exists() and not AuditLog.objects.exists()


def test_update_and_delete_are_blocked_in_django_and_postgres(post):
    post("FEE", 100)
    entry = LedgerEntry.objects.get()
    for attempt in (entry.save, entry.delete, LedgerEntry.objects.all().delete):
        with pytest.raises(AppendOnlyError):
            attempt()
    for sql in (
        "UPDATE abroad_ledgerentry SET memo = 'changed'",
        "DELETE FROM abroad_ledgerentry",
    ):
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(sql)
    assert post() == 100


def test_each_post_writes_one_audit_row(post, admin):
    post("FEE", 10_000, "DEPOSIT", 4_000)
    logs = list(AuditLog.objects.filter(action="ledger_post").order_by("id"))
    assert [log.object_id for log in logs] == list(
        LedgerEntry.objects.values_list("pk", flat=True)
    )
    assert logs[1].actor == admin
    assert logs[1].before == {"balance_cents": 10_000}
    assert logs[1].after["balance_cents"] == 6_000


def test_entry_is_rolled_back_if_the_audit_row_fails(app, admin, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("audit table unavailable")

    monkeypatch.setattr(AuditLog, "record", broken)
    with pytest.raises(RuntimeError), transaction.atomic():
        post_entry(app, "FEE", 100, admin, "x")
    assert not LedgerEntry.objects.exists()


def test_balances_do_not_mix_between_applications(post, app, admin):
    other = ApplicationFactory()
    post("FEE", 500)
    post_entry(other, "FEE", 70, admin, "x")
    empty = ApplicationFactory()
    rows = dict(with_balance(Application.objects.all()).values_list("pk", "balance_cents"))
    assert rows == {app.pk: 500, other.pk: 70, empty.pk: 0}


def test_money_formatting():
    assert [format_cents(c) for c in (0, 5, -5, 123_456)] == ["0.00", "0.05", "-0.05", "1234.56"]
    assert dollars(-123_456) == "-$1,234.56"
    assert balance_label(100) == "$1.00 owed" and balance_label(-100) == "$1.00 credit"
    assert "paid in full" in balance_label(0)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_refunds_at_once_cannot_spend_the_same_credit(post, app, admin):
    """Real threads and real commits: the row lock makes the second refund wait and fail."""
    post("DEPOSIT", 100)
    barrier, outcomes = threading.Barrier(2), []

    def refund():
        try:
            barrier.wait(timeout=10)
            post_entry(app, "REFUND", 100, admin, "refund")
            outcomes.append("posted")
        except LedgerError:
            outcomes.append("rejected")
        finally:
            connection.close()

    threads = [threading.Thread(target=refund) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["posted", "rejected"]
    assert balance(app) == 0

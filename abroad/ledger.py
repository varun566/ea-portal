"""Ledger rules and balance math, in integer cents.

balance = FEE + REFUND + ADJUSTMENT_UP - DEPOSIT - SCHOLARSHIP - ADJUSTMENT_DOWN

A positive balance is owed by the student. A negative balance is a credit owed to the
student; a refund pays that credit out, so it moves the balance back up toward zero.
"""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Case, F, IntegerField, Sum, Value, When
from django.db.models.functions import Coalesce

from .models import Application, AuditLog, LedgerEntry
from .permissions import EA_ADMIN, has_role

Kind = LedgerEntry.Kind
SIGN = {
    Kind.FEE: 1,
    Kind.REFUND: 1,
    Kind.ADJUSTMENT_UP: 1,
    Kind.DEPOSIT: -1,
    Kind.SCHOLARSHIP: -1,
    Kind.ADJUSTMENT_DOWN: -1,
}
MAX_AMOUNT_CENTS = 2_147_483_647  # upper limit of the Postgres integer column


class LedgerError(ValueError):
    """The entry breaks a posting rule. The message is safe to show to staff."""


def format_cents(cents):
    """-123456 -> "-1234.56". Integer math only, so nothing is ever rounded."""
    whole, part = divmod(abs(cents), 100)
    return f"{'-' if cents < 0 else ''}{whole}.{part:02d}"


def balance_expression(prefix=""):
    """SQL for the signed sum. Use prefix="ledger_entries__" when querying applications."""
    signed = Case(
        *[
            When(**{f"{prefix}kind": kind}, then=F(f"{prefix}amount_cents") * Value(sign))
            for kind, sign in SIGN.items()
        ],
        output_field=IntegerField(),
    )
    return Coalesce(Sum(signed), 0)


def balance(application):
    """Balance in cents, summed by the database."""
    return LedgerEntry.objects.filter(application=application).aggregate(
        total=balance_expression()
    )["total"]


def with_balance(applications):
    """Adds balance_cents to each application in a queryset, in one query."""
    return applications.annotate(balance_cents=balance_expression("ledger_entries__"))


@transaction.atomic
def post_entry(application, kind, amount_cents, created_by, memo):
    """The only supported way to add a ledger entry. Writes the audit row with it."""
    if not has_role(created_by, EA_ADMIN):
        raise PermissionDenied("Only an EA Admin can post ledger entries.")
    if kind not in SIGN:
        raise LedgerError(f"Unknown entry kind: {kind}")
    # type() rather than isinstance(): True is an int in Python, and floats are never money.
    if type(amount_cents) is not int or not 0 < amount_cents <= MAX_AMOUNT_CENTS:
        raise LedgerError("The amount must be a positive whole number of cents.")
    memo = (memo or "").strip()
    if not memo:
        raise LedgerError("A memo is required.")

    # Lock the application so two refunds posted at once cannot both use the same credit.
    Application.objects.select_for_update().get(pk=application.pk)
    before = balance(application)
    if kind == Kind.REFUND and amount_cents > -before:
        raise LedgerError("A refund cannot be larger than the credit owed to the student.")

    entry = LedgerEntry.objects.create(
        application=application,
        kind=kind,
        amount_cents=amount_cents,
        memo=memo,
        created_by=created_by,
    )
    AuditLog.record(
        created_by,
        "ledger_post",
        entry,
        before={"balance_cents": before},
        after={
            "application_id": application.pk,
            "kind": str(kind),
            "amount_cents": amount_cents,
            "balance_cents": before + SIGN[kind] * amount_cents,
        },
    )
    return entry

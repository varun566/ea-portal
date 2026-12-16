"""Random entry sequences against the real database, checked with separate arithmetic."""

from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra.django import TestCase

from abroad.ledger import LedgerError, balance, post_entry
from abroad.models import LedgerEntry

from .factories import ApplicationFactory, make_admin

# Small amounts make balances cross zero often, which is where refund bugs would hide.
AMOUNTS = st.one_of(st.integers(1, 50), st.integers(1, 5_000_000))
ENTRIES = st.lists(
    st.tuples(
        st.sampled_from(
            ["FEE", "DEPOSIT", "SCHOLARSHIP", "REFUND", "ADJUSTMENT_UP", "ADJUSTMENT_DOWN"]
        ),
        AMOUNTS,
    ),
    max_size=15,
)


def recount(entries):
    """The sign convention written out again, on purpose not using ledger.SIGN."""
    total = 0
    for kind, cents in entries:
        if kind in ("FEE", "REFUND", "ADJUSTMENT_UP"):
            total += cents
        else:
            total -= cents
    return total


class LedgerProperties(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = make_admin()

    @settings(max_examples=200, deadline=None)
    @given(ENTRIES)
    def test_balance_is_exact_and_refunds_never_overshoot(self, sequence):
        app = ApplicationFactory()
        accepted = []
        for kind, cents in sequence:
            credit = -recount(accepted)
            if kind == "REFUND" and cents > credit:
                with self.assertRaises(LedgerError):
                    post_entry(app, kind, cents, self.admin, "generated")
            else:
                post_entry(app, kind, cents, self.admin, "generated")
                accepted.append((kind, cents))

        stored = list(LedgerEntry.objects.values_list("kind", "amount_cents"))
        assert stored == accepted
        assert balance(app) == recount(accepted)
        # Replay what was stored: no refund may ever leave the student owing money.
        for position, (kind, _) in enumerate(stored, start=1):
            if kind == "REFUND":
                assert recount(stored[:position]) <= 0

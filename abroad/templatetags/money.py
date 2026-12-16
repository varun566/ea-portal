from django import template

from abroad.ledger import format_cents

register = template.Library()


@register.filter
def dollars(cents):
    """-123456 -> "-$1,234.56"."""
    whole, part = format_cents(abs(cents)).split(".")
    return f"{'-' if cents < 0 else ''}${int(whole):,}.{part}"


@register.filter
def balance_label(cents):
    """Says in words what a balance means, so nobody has to remember the sign rule."""
    if cents > 0:
        return f"{dollars(cents)} owed"
    if cents < 0:
        return f"{dollars(-cents)} credit"
    return "$0.00 (paid in full)"

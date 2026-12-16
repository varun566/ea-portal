"""Fixed forms for the portal pages. Questionnaire forms are built in forms_dynamic.py."""

from decimal import Decimal

from django import forms
from django.contrib.auth.models import User
from django.utils import timezone

from .ledger import MAX_AMOUNT_CENTS
from .models import InsuranceCertificate, LedgerEntry, Program, readable_date
from .permissions import ADVISOR


def date_input():
    return forms.DateInput({"type": "date"}, format="%Y-%m-%d")


class StartApplicationForm(forms.Form):
    program = forms.ModelChoiceField(queryset=Program.objects.none(), empty_label="Choose one")

    def __init__(self, *args, student, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["program"].queryset = Program.objects.filter(
            active=True, start_date__gt=timezone.localdate()
        ).exclude(applications__student=student)
        self.fields["program"].label_from_instance = lambda p: (
            f"{p.name}, {p.country} ({readable_date(p.start_date)} to {readable_date(p.end_date)})"
        )


class CertificateForm(forms.ModelForm):
    class Meta:
        model = InsuranceCertificate
        fields = ["provider", "policy_number", "coverage_start", "coverage_end", "file"]
        labels = {
            "provider": "Insurance company",
            "coverage_start": "First day of coverage",
            "coverage_end": "Last day of coverage",
            "file": "Certificate (PDF, up to 5 MB)",
        }
        widgets = {
            "coverage_start": date_input(),
            "coverage_end": date_input(),
            "file": forms.FileInput({"accept": "application/pdf,.pdf"}),
        }


class LedgerEntryForm(forms.Form):
    kind = forms.ChoiceField(label="Type", choices=LedgerEntry.Kind.choices)
    amount = forms.DecimalField(
        label="Amount in dollars",
        min_value=Decimal("0.01"),
        max_digits=10,
        decimal_places=2,
        help_text="Always positive. The type decides whether the balance goes up or down.",
    )
    memo = forms.CharField(max_length=300, help_text="For example: Deposit, check 1042")

    def clean_amount(self):
        # Decimal with at most two places, so this conversion is exact.
        cents = int(self.cleaned_data["amount"] * 100)
        if cents > MAX_AMOUNT_CENTS:
            raise forms.ValidationError("This amount is too large for one entry.")
        return cents


class RecommendationForm(forms.Form):
    approve = forms.TypedChoiceField(
        label="Recommendation",
        choices=[("yes", "Approve"), ("no", "Do not approve")],
        coerce=lambda value: value == "yes",
    )
    note = forms.CharField(max_length=500)


class AdvisorForm(forms.Form):
    advisor = forms.ModelChoiceField(
        queryset=User.objects.filter(groups__name=ADVISOR, is_active=True).order_by("username"),
        required=False,
        empty_label="No advisor",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["advisor"].label_from_instance = lambda u: u.get_full_name() or u.username

"""Gap detection. find_gaps() only reads the application it is given and returns a list.

It never writes to the database, sends email, or reads results/seeded_gaps.csv, so it can
be tested on its own and measured honestly against that file.
"""

from typing import NamedTuple

from django.utils import timezone

from .forms_dynamic import incomplete_questionnaires
from .models import Application, RiskFlag, readable_date

CHECKED_STATUSES = (
    Application.Status.SUBMITTED,
    Application.Status.UNDER_REVIEW,
    Application.Status.APPROVED,
)
VERIFY_WITHIN_DAYS = 7


class Gap(NamedTuple):
    kind: str
    detail: str


def find_gaps(application, required_questionnaires, today):
    """Everything that would leave this student travelling without cover or paperwork."""
    program = application.program
    if application.status not in CHECKED_STATUSES or program.end_date < today:
        return []

    gaps = []
    certificate = application.current_certificate
    if certificate is None:
        gaps.append(Gap(RiskFlag.Kind.MISSING_COI, "No insurance certificate has been uploaded."))
    elif problem := certificate.coverage_problem(program):
        # Includes cover that starts too late: the student is uninsured for part of the trip.
        gaps.append(Gap(RiskFlag.Kind.COI_ENDS_EARLY, problem))
    elif certificate.verified_at is None:
        uploaded = timezone.localtime(certificate.uploaded_at).date()
        if (today - uploaded).days > VERIFY_WITHIN_DAYS:
            detail = f"Uploaded {readable_date(uploaded)} and still waiting for staff to verify it."
            gaps.append(Gap(RiskFlag.Kind.COI_UNVERIFIED, detail))

    missing = incomplete_questionnaires(application, required_questionnaires)
    if missing:
        names = ", ".join(q.name for q in missing)
        gaps.append(Gap(RiskFlag.Kind.QUESTIONNAIRE_INCOMPLETE, f"Not complete: {names}."))
    return gaps

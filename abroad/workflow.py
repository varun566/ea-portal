"""Application status workflow and the other audited staff actions.

Draft -> Submitted -> Under Review -> Approved -> Completed
Draft | Submitted | Under Review | Approved -> Withdrawn
Under Review -> Submitted (returned to the student for changes)
"""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .forms_dynamic import incomplete_questionnaires
from .models import Application, AuditLog, InsuranceCertificate, Questionnaire, RiskFlag
from .permissions import ADVISOR, EA_ADMIN, RISK_OFFICER, STUDENT, has_role, is_owner

Status = Application.Status

# (from, to) -> the role allowed to make the move. Anything not listed is forbidden.
TRANSITIONS = {
    (Status.DRAFT, Status.SUBMITTED): STUDENT,
    (Status.SUBMITTED, Status.UNDER_REVIEW): EA_ADMIN,
    (Status.UNDER_REVIEW, Status.APPROVED): EA_ADMIN,
    (Status.UNDER_REVIEW, Status.SUBMITTED): EA_ADMIN,
    (Status.APPROVED, Status.COMPLETED): EA_ADMIN,
    (Status.DRAFT, Status.WITHDRAWN): STUDENT,
    (Status.SUBMITTED, Status.WITHDRAWN): STUDENT,
    (Status.UNDER_REVIEW, Status.WITHDRAWN): STUDENT,
    (Status.APPROVED, Status.WITHDRAWN): STUDENT,
}
OPEN_STATUSES = (Status.DRAFT, Status.SUBMITTED, Status.UNDER_REVIEW, Status.APPROVED)


class InvalidTransition(Exception):
    """The status change is not allowed. The message is safe to show to users."""


def _actor_may(application, role, actor):
    if role == STUDENT:
        return is_owner(actor, application)
    return has_role(actor, role)


def available_transitions(application, actor):
    return [
        new
        for (old, new), role in TRANSITIONS.items()
        if old == application.status and _actor_may(application, role, actor)
    ]


def missing_for_submission(application):
    """What the student still has to do, in plain language."""
    questionnaires = Questionnaire.objects.filter(active=True, required=True)
    missing = [
        f'Complete the "{q.name}" questionnaire'
        for q in incomplete_questionnaires(application, questionnaires)
    ]
    if application.current_certificate is None:
        missing.append("Upload your insurance certificate")
    return missing


@transaction.atomic
def transition(app, new_status, actor):
    """Moves an application to a new status, or raises InvalidTransition."""
    # Lock and re-read, so a stale page cannot repeat or skip a step.
    current = Application.objects.select_for_update().get(pk=app.pk)
    old_status = current.status
    role = TRANSITIONS.get((old_status, new_status))
    if role is None:
        raise InvalidTransition(f"Cannot move from {old_status} to {new_status}.")
    if not _actor_may(current, role, actor):
        raise InvalidTransition("You do not have permission to make this change.")
    if (old_status, new_status) == (Status.DRAFT, Status.SUBMITTED):
        missing = missing_for_submission(current)
        if missing:
            raise InvalidTransition("Before you can submit: " + "; ".join(missing) + ".")
        current.submitted_at = timezone.now()
    current.status = new_status
    current.save()
    AuditLog.record(
        actor, "status_change", current,
        before={"status": str(old_status)}, after={"status": str(new_status)},
    )
    # Keep the caller's copy in step with the database.
    app.status, app.submitted_at = current.status, current.submitted_at
    return app


def can_recommend(application, actor):
    return (
        has_role(actor, ADVISOR)
        and application.advisor_id == actor.pk
        and application.status in (Status.SUBMITTED, Status.UNDER_REVIEW)
    )


def recommend(application, actor, approve, note):
    """Advisors can recommend but not decide, so this only leaves an audit record."""
    if not can_recommend(application, actor):
        raise PermissionDenied
    return AuditLog.record(
        actor, "recommendation", application, after={"approve": approve, "note": note}
    )


def recommendations(application):
    return AuditLog.objects.filter(
        action="recommendation", object_type="Application", object_id=application.pk
    ).select_related("actor")


@transaction.atomic
def assign_advisor(application, advisor, actor):
    if not has_role(actor, EA_ADMIN):
        raise PermissionDenied
    before = application.advisor_id
    application.advisor = advisor
    application.save(update_fields=["advisor", "updated_at"])
    AuditLog.record(
        actor, "advisor_change", application,
        before={"advisor_id": before}, after={"advisor_id": application.advisor_id},
    )


@transaction.atomic
def verify_certificate(certificate, actor):
    """Risk Officer confirms a certificate. Only a current, full-coverage one qualifies."""
    if not has_role(actor, RISK_OFFICER):
        raise PermissionDenied
    application = certificate.application
    if application.current_certificate != certificate:
        raise ValueError("A newer certificate has been uploaded. Verify that one instead.")
    problem = certificate.coverage_problem(application.program)
    if problem:
        raise ValueError(f"This certificate cannot be verified. {problem}")
    # The filter makes a double click harmless: only the first one changes the row.
    changed = InsuranceCertificate.objects.filter(
        pk=certificate.pk, verified_at__isnull=True
    ).update(verified_by=actor, verified_at=timezone.now())
    if changed:
        AuditLog.record(
            actor, "certificate_verified", certificate,
            before={"verified": False}, after={"verified": True},
        )


@transaction.atomic
def resolve_flag(flag, actor, note):
    """Closes a flag by hand. If the gap is still there, the nightly check reopens it."""
    if not has_role(actor, RISK_OFFICER):
        raise PermissionDenied
    note = (note or "").strip()
    if not note:
        raise ValueError("A note is required to resolve a flag.")
    changed = RiskFlag.objects.filter(pk=flag.pk, resolved_at__isnull=True).update(
        resolved_at=timezone.now()
    )
    if not changed:
        raise ValueError("This flag is already resolved.")
    AuditLog.record(
        actor, "flag_resolved", flag,
        before={"open": True, "kind": flag.kind},
        after={"open": False, "note": note},
    )

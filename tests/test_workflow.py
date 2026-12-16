import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from abroad import workflow
from abroad.models import AuditLog, InsuranceCertificate, RiskFlag
from abroad.workflow import TRANSITIONS, InvalidTransition, Status, transition

from .factories import (
    CertificateFactory,
    QuestionnaireFactory,
    ResponseFactory,
    days_from_now,
    make_advisor,
    make_student,
)

pytestmark = pytest.mark.django_db

# Written out by hand from the spec, so a wrong table in workflow.py fails here.
ALLOWED = [
    ("draft", "submitted", "student"),
    ("submitted", "under_review", "admin"),
    ("under_review", "approved", "admin"),
    ("under_review", "submitted", "admin"),
    ("approved", "completed", "admin"),
    ("draft", "withdrawn", "student"),
    ("submitted", "withdrawn", "student"),
    ("under_review", "withdrawn", "student"),
    ("approved", "withdrawn", "student"),
]
ALL_STATUSES = [s.value for s in Status]
ALLOWED_PAIRS = {(old, new) for old, new, _ in ALLOWED}
FORBIDDEN = [
    (old, new) for old in ALL_STATUSES for new in ALL_STATUSES if (old, new) not in ALLOWED_PAIRS
]


def set_status(app, status):
    app.status = status
    app.save()


def test_table_matches_the_spec():
    assert set(TRANSITIONS) == ALLOWED_PAIRS


@pytest.mark.parametrize("old,new,who", ALLOWED)
def test_allowed_transition_is_saved_and_audited(people, old, new, who):
    set_status(people.app, old)
    CertificateFactory(application=people.app)
    actor = getattr(people, who)
    transition(people.app, new, actor)
    people.app.refresh_from_db()
    assert people.app.status == new
    log = AuditLog.objects.get(action="status_change")
    assert (log.actor, log.before, log.after) == (actor, {"status": old}, {"status": new})


@pytest.mark.parametrize("old,new", FORBIDDEN)
def test_forbidden_transition_changes_nothing(people, old, new):
    set_status(people.app, old)
    for actor in (people.student, people.admin, people.advisor, people.officer):
        with pytest.raises(InvalidTransition):
            transition(people.app, new, actor)
    people.app.refresh_from_db()
    assert people.app.status == old
    assert not AuditLog.objects.exists()


@pytest.mark.parametrize("old,new,who", ALLOWED)
def test_wrong_role_cannot_make_an_allowed_move(people, old, new, who):
    set_status(people.app, old)
    CertificateFactory(application=people.app)
    everyone = {"student", "advisor", "admin", "officer"}
    outsiders = [getattr(people, name) for name in everyone - {who}] + [make_student()]
    for actor in outsiders:
        with pytest.raises(InvalidTransition):
            transition(people.app, new, actor)


def test_submit_needs_questionnaires_and_certificate(people):
    form = QuestionnaireFactory(name="Travel plan")
    with pytest.raises(InvalidTransition) as error:
        transition(people.app, Status.SUBMITTED, people.student)
    assert "Travel plan" in str(error.value) and "insurance" in str(error.value)

    ResponseFactory(application=people.app, questionnaire=form)
    with pytest.raises(InvalidTransition, match="insurance"):
        transition(people.app, Status.SUBMITTED, people.student)

    CertificateFactory(application=people.app)
    transition(people.app, Status.SUBMITTED, people.student)
    assert people.app.submitted_at is not None


def test_stale_copy_cannot_repeat_a_step(people):
    set_status(people.app, "submitted")
    stale = type(people.app).objects.get(pk=people.app.pk)
    transition(people.app, "under_review", people.admin)
    with pytest.raises(InvalidTransition):
        transition(stale, "under_review", people.admin)


def test_verify_certificate_records_who_and_when(people):
    certificate = CertificateFactory(application=people.app)
    workflow.verify_certificate(certificate, people.officer)
    workflow.verify_certificate(certificate, people.officer)  # double click
    certificate.refresh_from_db()
    assert certificate.verified_by == people.officer and certificate.verified_at
    assert AuditLog.objects.filter(action="certificate_verified").count() == 1


def test_cannot_verify_short_coverage_or_a_replaced_certificate(people):
    old = CertificateFactory(application=people.app)
    short = CertificateFactory(application=people.app, coverage_end=days_from_now(70))
    with pytest.raises(ValueError, match="newer"):
        workflow.verify_certificate(old, people.officer)
    with pytest.raises(ValueError, match="Coverage ends"):
        workflow.verify_certificate(short, people.officer)
    assert not InsuranceCertificate.objects.filter(verified_at__isnull=False).exists()


def test_resolve_flag_needs_a_note_and_is_audited(people):
    now = timezone.now()
    flag = RiskFlag.objects.create(
        application=people.app, kind="missing_coi", detail="x",
        first_detected=now, last_detected=now,
    )
    with pytest.raises(ValueError, match="note"):
        workflow.resolve_flag(flag, people.officer, "  ")
    workflow.resolve_flag(flag, people.officer, "Policy received by fax")
    with pytest.raises(ValueError, match="already"):
        workflow.resolve_flag(flag, people.officer, "again")
    log = AuditLog.objects.get(action="flag_resolved")
    assert log.after["note"] == "Policy received by fax"


def test_only_the_assigned_advisor_can_recommend(people):
    set_status(people.app, "submitted")
    workflow.recommend(people.app, people.advisor, approve=True, note="Well prepared")
    assert workflow.recommendations(people.app).count() == 1
    people.app.refresh_from_db()
    assert people.app.status == "submitted"  # a recommendation decides nothing
    for actor in (make_advisor(), people.student, people.admin):
        with pytest.raises(PermissionDenied):
            workflow.recommend(people.app, actor, approve=True, note="x")

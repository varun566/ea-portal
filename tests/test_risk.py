import pytest
from django.utils import timezone

from abroad.models import InsuranceCertificate, QuestionnaireResponse
from abroad.risk import find_gaps

from .factories import (
    ApplicationFactory,
    CertificateFactory,
    ProgramFactory,
    QuestionnaireFactory,
    ResponseFactory,
    days_from_now,
    make_officer,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def form():
    return QuestionnaireFactory(name="Health")


@pytest.fixture
def clean_app(form):
    app = ApplicationFactory(status="submitted")
    ResponseFactory(application=app, questionnaire=form)
    CertificateFactory(application=app, verified_by=make_officer(), verified_at=timezone.now())
    return app


def kinds(app, questionnaires, today=None):
    return [gap.kind for gap in find_gaps(app, questionnaires, today or timezone.localdate())]


def test_clean_application_has_no_gaps(clean_app, form):
    assert kinds(clean_app, [form]) == []


def test_missing_certificate(clean_app, form):
    clean_app.certificates.all().delete()
    assert kinds(clean_app, [form]) == ["missing_coi"]


def test_coverage_must_include_first_and_last_day(clean_app, form):
    """clean_app's policy matches the trip exactly; one day less on either side is a gap."""
    certificate = clean_app.certificates.get()
    certificate.coverage_end = days_from_now(79)
    certificate.save()
    assert kinds(clean_app, [form]) == ["coi_ends_early"]
    certificate.coverage_end, certificate.coverage_start = days_from_now(80), days_from_now(61)
    certificate.save()
    (gap,) = find_gaps(clean_app, [form], timezone.localdate())
    assert gap.kind == "coi_ends_early" and "starts" in gap.detail


def test_latest_certificate_is_the_one_that_counts(clean_app, form):
    CertificateFactory(application=clean_app, coverage_end=days_from_now(70))
    assert kinds(clean_app, [form]) == ["coi_ends_early"]


def test_unverified_certificate_is_flagged_only_after_7_days(clean_app, form):
    InsuranceCertificate.objects.update(verified_at=None, verified_by=None)
    assert kinds(clean_app, [form], days_from_now(7)) == []
    assert kinds(clean_app, [form], days_from_now(8)) == ["coi_unverified"]


def test_unanswered_or_partly_answered_questionnaire(clean_app, form):
    other = QuestionnaireFactory(name="Lodging")
    (gap,) = find_gaps(clean_app, [form, other], timezone.localdate())
    assert gap.kind == "questionnaire_incomplete" and "Lodging" in gap.detail
    QuestionnaireResponse.objects.update(answers={"contact": ""})
    assert kinds(clean_app, [form]) == ["questionnaire_incomplete"]


def test_optional_and_other_program_type_questionnaires_are_ignored(clean_app, form):
    optional = QuestionnaireFactory(required=False)
    other_type = QuestionnaireFactory(program_types=["credit"])
    assert kinds(clean_app, [form, optional, other_type]) == []


def test_several_gaps_are_all_reported(form):
    app = ApplicationFactory(status="approved")
    assert kinds(app, [form]) == ["missing_coi", "questionnaire_incomplete"]


@pytest.mark.parametrize("status", ["draft", "withdrawn", "completed"])
def test_other_statuses_are_skipped(form, status):
    assert kinds(ApplicationFactory(status=status), [form]) == []


def test_ended_programs_are_skipped_but_the_last_day_still_counts(form):
    program = ProgramFactory(start_date=days_from_now(-10), end_date=days_from_now(0))
    app = ApplicationFactory(status="approved", program=program)
    assert kinds(app, [form]) == ["missing_coi", "questionnaire_incomplete"]
    assert kinds(app, [form], days_from_now(1)) == []


def test_detection_does_not_write(clean_app, form, django_assert_num_queries):
    app = type(clean_app).objects.select_related("program").prefetch_related(
        "certificates", "responses__questionnaire"
    ).get()
    with django_assert_num_queries(0):
        find_gaps(app, [form], timezone.localdate())

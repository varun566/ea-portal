import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from abroad.ledger import balance, post_entry
from abroad.models import Application, AuditLog, RiskFlag

from .factories import (
    PDF_BYTES,
    CertificateFactory,
    ProgramFactory,
    QuestionnaireFactory,
    ResponseFactory,
    days_from_now,
)

pytestmark = pytest.mark.django_db

# page -> the roles that may open it (everyone else gets 403)
PAGES = {
    "my_applications": {"student"},
    "start_application": {"student"},
    "advisees": {"advisor"},
    "staff_dashboard": {"admin"},
    "staff_applications": {"admin", "officer"},
    "risk_dashboard": {"officer"},
}
HOME = {
    "student": "my_applications",
    "advisor": "advisees",
    "admin": "staff_dashboard",
    "officer": "risk_dashboard",
}


@pytest.fixture
def busy_app(people):
    """An application with something in every section of the page."""
    app, now = people.app, timezone.now()
    app.status = "submitted"
    app.save()
    ResponseFactory(application=app, questionnaire=QuestionnaireFactory())
    QuestionnaireFactory(required=False)
    CertificateFactory(application=app, coverage_end=days_from_now(70))
    RiskFlag.objects.create(
        application=app, kind="coi_ends_early", detail="Coverage ends early",
        first_detected=now, last_detected=now,
    )
    post_entry(app, "FEE", 125_000, people.admin, "Program fee")
    post_entry(app, "DEPOSIT", 25_050, people.admin, "Deposit")
    return app


@pytest.mark.parametrize("role", list(HOME))
def test_every_page_for_every_role(client, people, busy_app, role):
    client.force_login(getattr(people, role))
    for page, allowed in PAGES.items():
        assert client.get(reverse(page)).status_code == (200 if role in allowed else 403), page
    assert client.get(reverse("application_detail", args=[busy_app.pk])).status_code == 200
    assert client.get(reverse("home")).url == reverse(HOME[role])


def test_anonymous_users_are_sent_to_sign_in(client, people):
    for page in [*PAGES, "home"]:
        response = client.get(reverse(page))
        assert response.status_code == 302 and response.url.startswith(reverse("login"))
    assert client.get(reverse("login")).status_code == 200


def test_balance_is_shown_to_student_and_hidden_from_advisor(client, people, busy_app):
    url = reverse("application_detail", args=[busy_app.pk])
    client.force_login(people.student)
    assert "$999.50 owed" in client.get(url).content.decode()
    client.force_login(people.advisor)
    page = client.get(url).content.decode()
    assert "999.50" not in page and "Sample Travel Cover" not in page


def test_student_journey_from_start_to_submit(client, people):
    """The same steps as task 1 of the usability test."""
    program, form = ProgramFactory(), QuestionnaireFactory()
    client.force_login(people.student)
    response = client.post(reverse("start_application"), {"program": program.pk})
    app = Application.objects.get(program=program)
    detail = reverse("application_detail", args=[app.pk])
    assert response.url == detail and app.status == "draft"

    status_url = reverse("change_status", args=[app.pk])
    page = client.post(status_url, {"new_status": "submitted"}, follow=True).content.decode()
    assert "Before you can submit" in page

    client.post(reverse("questionnaire", args=[app.pk, form.pk]), {"contact": "Sample Person"})
    upload = {
        "provider": "Sample Cover", "policy_number": "TEST-1",
        "coverage_start": program.start_date, "coverage_end": program.end_date,
        "file": SimpleUploadedFile("my name.pdf", PDF_BYTES),
    }
    assert client.post(reverse("upload_certificate", args=[app.pk]), upload).status_code == 302
    client.post(status_url, {"new_status": "submitted"})
    app.refresh_from_db()
    assert app.status == "submitted"
    assert "my name" not in app.current_certificate.file.name


def test_upload_warns_when_coverage_is_short_and_rejects_bad_files(client, people):
    client.force_login(people.student)
    url = reverse("upload_certificate", args=[people.app.pk])
    data = {
        "provider": "Sample Cover", "policy_number": "TEST-1",
        "coverage_start": people.app.program.start_date, "coverage_end": days_from_now(70),
    }
    bad = client.post(url, {**data, "file": SimpleUploadedFile("coi.pdf", b"plain text")})
    assert bad.status_code == 200 and "not a PDF" in bad.content.decode()
    assert people.app.certificates.count() == 0
    short = client.post(url, {**data, "file": SimpleUploadedFile("c.pdf", PDF_BYTES)}, follow=True)
    assert "does not cover your whole trip" in short.content.decode()


def test_closed_application_cannot_be_edited(client, people):
    people.app.status = "withdrawn"
    people.app.save()
    client.force_login(people.student)
    assert client.get(reverse("upload_certificate", args=[people.app.pk])).status_code == 403


def test_started_or_past_programs_are_not_offered(client, people):
    past = ProgramFactory(name="Past", start_date=days_from_now(-5), end_date=days_from_now(5))
    ProgramFactory(name="Inactive", active=False)
    client.force_login(people.student)
    page = client.get(reverse("start_application")).content.decode()
    assert "Past" not in page and "Inactive" not in page
    client.post(reverse("start_application"), {"program": past.pk})
    assert not Application.objects.filter(program=past).exists()


def test_ledger_form_shows_rule_errors(client, people, busy_app):
    client.force_login(people.admin)
    url = reverse("post_ledger_entry", args=[busy_app.pk])
    page = client.post(url, {"kind": "REFUND", "amount": "5.00", "memo": "x"})
    assert page.status_code == 200 and "larger than the credit" in page.content.decode()
    for amount in ("0", "-5", "1.005", "99999999.99"):
        assert client.post(url, {"kind": "FEE", "amount": amount, "memo": "x"}).status_code == 200
    assert balance(busy_app) == 99_950


def test_staff_list_filters_by_status(client, people, busy_app):
    client.force_login(people.admin)
    page = client.get(reverse("staff_applications"), {"status": "submitted"}).context["page"]
    assert [a.pk for a in page] == [busy_app.pk]
    assert page[0].balance_cents == 99_950


def test_admin_assigns_advisor_and_advisor_recommends(client, people, busy_app):
    client.force_login(people.admin)
    url = reverse("assign_advisor", args=[people.other_app.pk])
    client.post(url, {"advisor": people.advisor.pk})
    people.other_app.refresh_from_db()
    assert people.other_app.advisor == people.advisor
    # Only advisors can be picked.
    client.post(reverse("assign_advisor", args=[busy_app.pk]), {"advisor": people.student.pk})
    busy_app.refresh_from_db()
    assert busy_app.advisor == people.advisor

    client.force_login(people.advisor)
    url = reverse("recommend", args=[busy_app.pk])
    client.post(url, {"approve": "no", "note": ""})
    assert not AuditLog.objects.filter(action="recommendation").exists()
    client.post(url, {"approve": "no", "note": "Needs a plan"})
    client.force_login(people.admin)
    page = client.get(reverse("application_detail", args=[busy_app.pk])).content.decode()
    assert "Do not approve" in page and "Needs a plan" in page


def test_user_without_a_role_gets_an_explanation(client, django_user_model):
    client.force_login(django_user_model.objects.create_user("norole"))
    assert "no role yet" in client.get(reverse("home")).content.decode()

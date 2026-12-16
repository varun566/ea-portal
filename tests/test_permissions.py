"""The role table from spec section 6.1, one test per row."""

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from abroad.ledger import post_entry
from abroad.models import LedgerEntry, RiskFlag
from abroad.permissions import visible_applications

from .factories import CertificateFactory, UserFactory, make_user

pytestmark = pytest.mark.django_db
ALL = ["student", "advisor", "admin", "officer"]


def status_for(client, people, role, name, *args, data=None):
    client.force_login(getattr(people, role))
    url = reverse(name, args=args)
    return (client.post(url, data) if data is not None else client.get(url)).status_code


def test_visible_applications_per_role(people):
    def seen(user):
        return set(visible_applications(user))

    assert seen(people.student) == {people.app}
    assert seen(people.advisor) == {people.app}
    assert seen(people.admin) == {people.app, people.other_app}
    assert seen(people.officer) == {people.app, people.other_app}
    assert seen(AnonymousUser()) == set()
    nobody = UserFactory()
    nobody.groups.clear()
    assert seen(User.objects.get(pk=nobody.pk)) == set()


def test_roles_do_not_leak_into_each_other(people):
    """A student who is listed as someone's advisor gains nothing from it."""
    people.other_app.advisor = people.student
    people.other_app.save()
    assert set(visible_applications(people.student)) == {people.app}


@pytest.mark.parametrize("role", ["student", "advisor"])
@pytest.mark.parametrize(
    "name", ["application_detail", "ledger", "upload_certificate", "change_status"]
)
def test_out_of_scope_application_is_404_not_403(client, people, role, name):
    data = {"new_status": "withdrawn"} if name == "change_status" else None
    assert status_for(client, people, role, name, people.other_app.pk, data=data) == 404
    # Identical to an ID that does not exist, so nothing is confirmed.
    assert status_for(client, people, role, name, 999_999, data=data) == 404


def test_out_of_scope_certificate_and_questionnaire_are_404(client, people):
    certificate = CertificateFactory(application=people.other_app)
    args = (people.other_app.pk, certificate.pk)
    assert status_for(client, people, "student", "certificate_file", *args) == 404
    assert status_for(client, people, "student", "questionnaire", people.other_app.pk, 1) == 404
    # Another student's certificate cannot be reached through your own application either.
    args = (people.app.pk, certificate.pk)
    assert status_for(client, people, "student", "certificate_file", *args) == 404


def test_certificate_file_access(client, people):
    certificate = CertificateFactory(application=people.app)
    results = {
        role: status_for(client, people, role, "certificate_file", people.app.pk, certificate.pk)
        for role in ALL
    }
    assert results == {"student": 200, "advisor": 403, "admin": 200, "officer": 200}


def test_only_students_submit_or_withdraw_their_own(client, people):
    for role in ("advisor", "admin", "officer"):
        status_for(
            client, people, role, "change_status", people.app.pk, data={"new_status": "withdrawn"}
        )
        people.app.refresh_from_db()
        assert people.app.status == "draft"
    status_for(
        client, people, "student", "change_status", people.app.pk, data={"new_status": "withdrawn"}
    )
    people.app.refresh_from_db()
    assert people.app.status == "withdrawn"


def test_only_ea_admin_moves_status(client, people):
    people.app.status = "submitted"
    people.app.save()
    for role in ("student", "advisor", "officer", "admin"):
        status_for(
            client, people, role, "change_status", people.app.pk,
            data={"new_status": "under_review"},
        )
        people.app.refresh_from_db()
        assert people.app.status == ("under_review" if role == "admin" else "submitted")


@pytest.mark.parametrize("name", ["program", "questionnaire"])
def test_only_ea_admin_configures(client, people, name):
    # is_staff only opens the admin site; the role still decides what is inside.
    User.objects.update(is_staff=True)
    people = type(people)(
        **{k: User.objects.get(pk=getattr(people, k).pk) for k in ALL}
    )
    for page in ("changelist", "add"):
        results = {
            role: status_for(client, people, role, f"admin:abroad_{name}_{page}") for role in ALL
        }
        assert results == {"student": 403, "advisor": 403, "admin": 200, "officer": 403}


def test_audited_models_are_read_only_in_admin(client, people):
    for model in ("ledgerentry", "auditlog", "application", "riskflag"):
        assert status_for(client, people, "admin", f"admin:abroad_{model}_changelist") == 200
        assert status_for(client, people, "admin", f"admin:abroad_{model}_add") == 403


def test_only_risk_officer_verifies_and_resolves(client, people):
    certificate = CertificateFactory(application=people.app)
    now = timezone.now()
    flag = RiskFlag.objects.create(
        application=people.app, kind="coi_unverified", detail="x",
        first_detected=now, last_detected=now,
    )
    for role in ("student", "advisor", "admin"):
        assert status_for(
            client, people, role, "verify_certificate", certificate.pk, data={}
        ) == 403
        assert status_for(
            client, people, role, "resolve_flag", flag.pk, data={"note": "x"}
        ) == 403
    status_for(client, people, "officer", "verify_certificate", certificate.pk, data={})
    status_for(client, people, "officer", "resolve_flag", flag.pk, data={"note": "checked"})
    certificate.refresh_from_db()
    flag.refresh_from_db()
    assert certificate.verified_at and flag.resolved_at


def test_only_ea_admin_posts_ledger_entries(client, people):
    data = {"kind": "FEE", "amount": "10.00", "memo": "Fee"}
    results = {
        role: status_for(client, people, role, "post_ledger_entry", people.app.pk, data=data)
        for role in ALL
    }
    assert results == {"student": 403, "advisor": 403, "admin": 302, "officer": 403}
    assert LedgerEntry.objects.get().amount_cents == 1000
    for user in (people.student, people.advisor, people.officer):
        with pytest.raises(PermissionDenied):
            post_entry(people.app, "FEE", 1, user, "x")


def test_ledger_viewing(client, people):
    results = {role: status_for(client, people, role, "ledger", people.app.pk) for role in ALL}
    assert results == {"student": 200, "advisor": 403, "admin": 200, "officer": 200}


def test_inactive_user_has_no_role():
    user = make_user("EA Admin", is_active=False)
    assert not visible_applications(user).exists()

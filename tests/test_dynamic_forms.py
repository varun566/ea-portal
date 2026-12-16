import json

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from abroad.forms_dynamic import (
    build_form,
    incomplete_questionnaires,
    is_complete,
    publish_new_version,
    readable_answers,
    to_json,
    validate_schema,
)
from abroad.models import AuditLog, Questionnaire, QuestionnaireResponse

from .factories import SCHEMA, QuestionnaireFactory, ResponseFactory


def schema_for(kind, required=True, **extra):
    if kind in ("choice", "multichoice"):
        extra.setdefault("choices", ["A", "B"])
    return {"fields": [{"name": "q", "label": "Q", "type": kind, "required": required, **extra}]}


@pytest.mark.parametrize(
    "kind,raw,stored",
    [
        ("text", "hello", "hello"),
        ("textarea", "two\nlines", "two\nlines"),
        ("date", "2027-03-01", "2027-03-01"),
        ("choice", "A", "A"),
        ("multichoice", ["A", "B"], ["A", "B"]),
        ("boolean", "on", True),
        ("number", "3", 3),
        ("number", "2.5", 2.5),
    ],
)
def test_each_type_validates_and_stores_plain_json(kind, raw, stored):
    validate_schema(schema_for(kind))
    form = build_form(schema_for(kind))({"q": raw})
    assert form.is_valid(), form.errors
    answers = to_json(form.cleaned_data)
    assert json.loads(json.dumps(answers)) == {"q": stored}


@pytest.mark.parametrize(
    "kind,raw",
    [("date", "soon"), ("choice", "Z"), ("multichoice", ["Z"]), ("number", "many"),
     ("number", "1e999999999")],
)
def test_bad_values_are_rejected(kind, raw):
    assert not build_form(schema_for(kind))({"q": raw}).is_valid()


@pytest.mark.parametrize(
    "kind", ["text", "textarea", "date", "choice", "multichoice", "boolean", "number"]
)
def test_required_and_optional(kind):
    assert not build_form(schema_for(kind, required=True))({}).is_valid()
    optional = build_form(schema_for(kind, required=False))({})
    assert optional.is_valid()
    json.dumps(to_json(optional.cleaned_data))


@pytest.mark.parametrize(
    "schema",
    [
        {},
        [],
        {"fields": []},
        {"fields": [{"name": "q", "label": "Q"}]},
        {"fields": [{"name": "Bad Name", "label": "Q", "type": "text"}]},
        {"fields": [{"name": "q", "label": "Q", "type": "choice"}]},
        {"fields": [{"name": "q", "label": "Q", "type": "text", "choices": ["A"]}]},
        {"fields": [{"name": "q", "label": "Q", "type": "text", "requird": True}]},
        {"fields": SCHEMA["fields"][:1] * 2},
        schema_for("file_upload"),
    ],
    ids=["empty", "list", "no fields", "no type", "bad name", "no choices",
         "extra choices", "typo key", "duplicate name", "unknown type"],
)
def test_invalid_schemas_are_rejected(schema):
    with pytest.raises(ValidationError):
        validate_schema(schema)


@pytest.mark.django_db
def test_zero_counts_as_an_answer_but_blank_does_not():
    response = ResponseFactory(
        questionnaire=QuestionnaireFactory(schema=schema_for("number")), answers={"q": 0}
    )
    assert is_complete(response)
    response.answers = {"q": None}
    assert not is_complete(response)


@pytest.mark.django_db
def test_new_version_keeps_old_answers_and_old_questions(people):
    old = QuestionnaireFactory(name="Health")
    response = ResponseFactory(application=people.app, questionnaire=old)
    new = publish_new_version("Health", schema_for("text"), True, old.program_types, people.admin)

    old.refresh_from_db()
    response.refresh_from_db()
    assert (new.version, new.active, old.active) == (2, True, False)
    assert old.schema == SCHEMA and response.questionnaire == old
    assert readable_answers(response)[0] == ("Emergency contact", "Sample Person")
    # Answering version 1 still counts, so an edit does not flag everyone overnight.
    assert incomplete_questionnaires(people.app, [new]) == []
    log = AuditLog.objects.get(action="questionnaire_edit")
    assert (log.before["version"], log.after["version"]) == (1, 2)


# --- Through the Django admin, as an EA Admin would do it ---


def admin_payload(**changes):
    return {
        "name": "Health", "schema": json.dumps(SCHEMA), "required": "on",
        "program_types": ["independent_travel"], "active": "on", **changes,
    }


@pytest.mark.django_db
def test_admin_add_edit_and_reject(client, people):
    client.force_login(people.admin)
    add = reverse("admin:abroad_questionnaire_add")
    assert client.post(add, admin_payload()).status_code == 302
    first = Questionnaire.objects.get()
    change = reverse("admin:abroad_questionnaire_change", args=[first.pk])
    assert client.get(change).status_code == 200

    # An unknown type is refused with a message on the page.
    page = client.post(change, admin_payload(schema=json.dumps(schema_for("file_upload"))))
    assert page.status_code == 200 and "schema" in page.context["adminform"].form.errors
    assert Questionnaire.objects.count() == 1

    # A valid edit publishes version 2 and leaves version 1 untouched.
    assert client.post(
        change, admin_payload(schema=json.dumps(schema_for("date")))
    ).status_code == 302
    rows = Questionnaire.objects.order_by("version").values_list("version", "active", "schema")
    assert list(rows) == [(1, False, SCHEMA), (2, True, schema_for("date"))]

    # The old version cannot be switched back on while version 2 is active.
    assert client.post(change, admin_payload()).status_code == 200
    # Saving with no changes to the questions does not create a version.
    second = Questionnaire.objects.get(version=2)
    change2 = reverse("admin:abroad_questionnaire_change", args=[second.pk])
    payload = admin_payload(schema=json.dumps(schema_for("date")))
    del payload["active"]
    assert client.post(change2, payload).status_code == 302
    second.refresh_from_db()
    assert not second.active and Questionnaire.objects.count() == 2


@pytest.mark.django_db
def test_student_fills_questionnaire(client, people):
    form = QuestionnaireFactory()
    client.force_login(people.student)
    url = reverse("questionnaire", args=[people.app.pk, form.pk])
    assert client.post(url, {"notes": "no contact"}).status_code == 200
    assert not QuestionnaireResponse.objects.exists()
    assert client.post(url, {"contact": "Sample Person"}).status_code == 302
    assert QuestionnaireResponse.objects.get().answers["contact"] == "Sample Person"


@pytest.mark.django_db
def test_complete_answers_lock_once_review_starts(client, people):
    response = ResponseFactory(application=people.app, questionnaire=QuestionnaireFactory())
    missing = QuestionnaireFactory()
    people.app.status = "under_review"
    people.app.save()
    client.force_login(people.student)
    client.post(
        reverse("questionnaire", args=[people.app.pk, response.questionnaire_id]),
        {"contact": "Changed"},
    )
    response.refresh_from_db()
    assert response.answers["contact"] == "Sample Person"
    # A missing one can still be filled in, because the risk check asks for it.
    client.post(
        reverse("questionnaire", args=[people.app.pk, missing.pk]), {"contact": "Sample"}
    )
    assert missing.responses.count() == 1

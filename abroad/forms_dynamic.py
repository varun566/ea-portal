"""Configurable questionnaires: validate a JSON schema, then build a Django form from it."""

from datetime import date
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from jsonschema import Draft202012Validator

from .models import AuditLog, Questionnaire

CHOICE_TYPES = ["choice", "multichoice"]
PLAIN_TYPES = ["text", "textarea", "date", "boolean", "number"]

# The shape every questionnaire schema must have. "choices" is required for the two
# choice types and not allowed on the others.
META_SCHEMA = {
    "type": "object",
    "required": ["fields"],
    "additionalProperties": False,
    "properties": {
        "fields": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["name", "label", "type"],
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,59}$"},
                    "label": {"type": "string", "minLength": 1},
                    "type": {"enum": PLAIN_TYPES + CHOICE_TYPES},
                    "required": {"type": "boolean"},
                    "choices": {
                        "type": "array",
                        "minItems": 1,
                        "uniqueItems": True,
                        "items": {"type": "string", "minLength": 1},
                    },
                },
                "if": {"properties": {"type": {"enum": CHOICE_TYPES}}},
                "then": {"required": ["choices"]},
                "else": {"not": {"required": ["choices"]}},
            },
        }
    },
}


def validate_schema(schema):
    """Raises ValidationError with one readable line per problem."""
    problems = []
    for error in Draft202012Validator(META_SCHEMA).iter_errors(schema):
        path = list(error.absolute_path)
        where = f"Question {path[1] + 1}: " if len(path) > 1 else ""
        if error.validator == "not":
            problems.append(f'{where}"choices" is only allowed for choice and multichoice.')
        else:
            problems.append(f"{where}{error.message}")
    if not problems:
        names = [field["name"] for field in schema["fields"]]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            problems.append(f"Question names must be unique. Repeated: {', '.join(duplicates)}")
    if problems:
        raise ValidationError(problems)


def build_field(spec):
    options = {"label": spec["label"], "required": spec.get("required", False)}
    kind = spec["type"]
    if kind == "text":
        return forms.CharField(max_length=500, **options)
    if kind == "textarea":
        return forms.CharField(max_length=5000, widget=forms.Textarea({"rows": 4}), **options)
    if kind == "date":
        widget = forms.DateInput({"type": "date"}, format="%Y-%m-%d")
        return forms.DateField(widget=widget, **options)
    if kind == "number":
        return forms.DecimalField(max_digits=15, decimal_places=4, **options)
    if kind == "boolean":
        return forms.BooleanField(**options)
    choices = [(choice, choice) for choice in spec.get("choices", [])]
    if kind == "choice":
        return forms.ChoiceField(choices=[("", "Choose one"), *choices], **options)
    if kind == "multichoice":
        return forms.MultipleChoiceField(
            choices=choices, widget=forms.CheckboxSelectMultiple, **options
        )
    raise ValueError(f"Unknown question type: {kind}")


def build_form(schema):
    """Returns a Django Form class with one field per question."""
    fields = {spec["name"]: build_field(spec) for spec in schema["fields"]}
    return type("QuestionnaireForm", (forms.Form,), fields)


def to_json(cleaned_data):
    """Form values -> plain JSON values for QuestionnaireResponse.answers."""

    def convert(value):
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, Decimal):
            return int(value) if value == int(value) else float(value)
        return value

    return {name: convert(value) for name, value in cleaned_data.items()}


def readable_answers(response):
    """(label, text) pairs, using the questions of the version that was answered."""

    def text(value):
        if isinstance(value, bool):
            return "Yes" if value else "No"
        if isinstance(value, list):
            return ", ".join(value)
        return "" if value is None else value

    return [
        (field["label"], text(response.answers.get(field["name"])))
        for field in response.questionnaire.schema["fields"]
    ]


# --- Which questionnaires apply, and are they done? ---


def applicable(program_type, questionnaires):
    return [q for q in questionnaires if q.active and program_type in q.program_types]


def response_for(application, questionnaire):
    """The newest answers to any version of this questionnaire.

    Matching by name means publishing a new version does not suddenly mark everyone who
    answered the old one as incomplete. Filtering in Python uses prefetched rows.
    """
    matches = [
        r for r in application.responses.all() if r.questionnaire.name == questionnaire.name
    ]
    return max(matches, key=lambda r: r.questionnaire.version, default=None)


def _is_blank(value):
    # "is False" on purpose: 0 is a real answer to a number question.
    return value is None or value is False or value in ("", [])


def is_complete(response):
    """Every required question of the version that was answered has a value."""
    if response is None:
        return False
    return all(
        not _is_blank(response.answers.get(field["name"]))
        for field in response.questionnaire.schema["fields"]
        if field.get("required")
    )


def incomplete_questionnaires(application, questionnaires):
    """Required questionnaires for this program type that are not fully answered."""
    return [
        q
        for q in applicable(application.program.program_type, questionnaires)
        if q.required and not is_complete(response_for(application, q))
    ]


# --- Versioning ---


def _snapshot(questionnaire):
    return {
        "version": questionnaire.version,
        "schema": questionnaire.schema,
        "required": questionnaire.required,
        "program_types": questionnaire.program_types,
        "active": questionnaire.active,
    }


@transaction.atomic
def publish_new_version(name, schema, required, program_types, actor):
    """Saves an edit as the next version and makes it the active one."""
    validate_schema(schema)
    versions = Questionnaire.objects.filter(name=name)
    # Lock existing versions so two simultaneous edits get different version numbers.
    previous = list(versions.select_for_update())
    live = next((q for q in previous if q.active), None)
    latest = versions.aggregate(latest=Max("version"))["latest"] or 0
    versions.update(active=False)
    new = Questionnaire.objects.create(
        name=name,
        version=latest + 1,
        schema=schema,
        required=required,
        program_types=program_types,
    )
    AuditLog.record(
        actor,
        "questionnaire_edit",
        new,
        before=_snapshot(live) if live else None,
        after=_snapshot(new),
    )
    return new


@transaction.atomic
def set_active(questionnaire, active, actor):
    before = Questionnaire.objects.get(pk=questionnaire.pk).active
    questionnaire.active = active
    questionnaire.save(update_fields=["active"])
    AuditLog.record(
        actor, "questionnaire_edit", questionnaire,
        before={"active": before}, after={"active": active},
    )

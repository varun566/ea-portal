"""Django admin: EA Admins configure programs and questionnaires here.

Access follows the portal roles instead of per-user Django permissions, so the role
table stays the single source of truth. Every other model is listed read-only, because
changes to those must go through audited code.
"""

import json

from django import forms
from django.contrib import admin

from .forms_dynamic import publish_new_version, set_active, validate_schema
from .models import (
    Application,
    AuditLog,
    InsuranceCertificate,
    LedgerEntry,
    Program,
    Questionnaire,
    QuestionnaireResponse,
    RiskFlag,
)
from .permissions import EA_ADMIN, has_role


def _is_admin(request):
    return request.user.is_superuser or has_role(request.user, EA_ADMIN)


class ConfigAdmin(admin.ModelAdmin):
    """Editable by EA Admins. Nothing is deleted; untick "active" instead."""

    def has_module_permission(self, request):
        return _is_admin(request)

    def has_view_permission(self, request, obj=None):
        return _is_admin(request)

    def has_add_permission(self, request):
        return _is_admin(request)

    def has_change_permission(self, request, obj=None):
        return _is_admin(request)

    def has_delete_permission(self, request, obj=None):
        return False


class ReadOnlyAdmin(ConfigAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Program)
class ProgramAdmin(ConfigAdmin):
    list_display = ["code", "name", "country", "program_type", "start_date", "end_date", "active"]
    list_filter = ["program_type", "active"]
    search_fields = ["code", "name", "country"]


class IndentedJSONField(forms.JSONField):
    """Shows the schema with line breaks, so staff can read and edit it."""

    def prepare_value(self, value):
        return value if isinstance(value, str) else json.dumps(value, indent=2)


class QuestionnaireAdminForm(forms.ModelForm):
    schema = IndentedJSONField(
        help_text="The questions, as JSON. See the staff SOP for the format.",
        widget=forms.Textarea({"rows": 24, "cols": 90, "spellcheck": "false"}),
    )
    program_types = forms.MultipleChoiceField(
        choices=Program.Type.choices, widget=forms.CheckboxSelectMultiple
    )

    class Meta:
        model = Questionnaire
        fields = ["name", "schema", "required", "program_types", "active"]

    def clean_name(self):
        name = self.cleaned_data["name"]
        if Questionnaire.objects.filter(name=name).exists():
            raise forms.ValidationError("This name is in use. Edit it to publish a new version.")
        return name

    def clean_schema(self):
        schema = self.cleaned_data["schema"]
        validate_schema(schema)
        return schema

    def content_changed(self):
        return bool({"schema", "required", "program_types"} & set(self.changed_data))

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("active"):
            if self.instance.pk is None or self.content_changed():
                self.add_error("active", "Tick this box to publish these questions.")
        elif self.instance.pk:
            others = Questionnaire.objects.filter(name=self.instance.name, active=True)
            if others.exclude(pk=self.instance.pk).exists():
                self.add_error("active", "A different version is active. Edit that one instead.")
        return cleaned


@admin.register(Questionnaire)
class QuestionnaireAdmin(ConfigAdmin):
    """Changing the questions publishes a new version instead of editing the old one."""

    form = QuestionnaireAdminForm
    list_display = ["name", "version", "required", "active", "program_types"]
    list_filter = ["active", "required"]

    def get_readonly_fields(self, request, obj=None):
        # Versions are linked by name, so the name is fixed once it exists.
        return ["name", "version"] if obj else []

    def save_model(self, request, obj, form, change):
        if change and not form.content_changed():
            set_active(obj, obj.active, request.user)
            return
        new = publish_new_version(
            obj.name, obj.schema, obj.required, obj.program_types, request.user
        )
        # Point the admin's "saved" message and history entry at the new version.
        obj.pk, obj.version = new.pk, new.version


@admin.register(Application)
class ApplicationAdmin(ReadOnlyAdmin):
    list_display = ["id", "student", "advisor", "program", "status", "submitted_at"]
    list_filter = ["status"]
    list_select_related = ["student", "advisor", "program"]


@admin.register(QuestionnaireResponse)
class QuestionnaireResponseAdmin(ReadOnlyAdmin):
    list_display = ["id", "application", "questionnaire", "submitted_at"]
    list_select_related = ["application", "questionnaire"]


@admin.register(InsuranceCertificate)
class InsuranceCertificateAdmin(ReadOnlyAdmin):
    list_display = ["id", "application", "coverage_start", "coverage_end", "verified_by"]
    list_select_related = ["application", "verified_by"]
    # The default file link would point at a public media URL, which does not exist.
    exclude = ["file"]


@admin.register(RiskFlag)
class RiskFlagAdmin(ReadOnlyAdmin):
    list_display = ["id", "application", "kind", "first_detected", "last_reminded", "resolved_at"]
    list_filter = ["kind"]
    list_select_related = ["application"]


@admin.register(LedgerEntry)
class LedgerEntryAdmin(ReadOnlyAdmin):
    list_display = ["id", "application", "kind", "amount_cents", "memo", "created_by", "created_at"]
    list_filter = ["kind"]
    list_select_related = ["application", "created_by"]


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    list_display = ["id", "at", "actor", "action", "object_type", "object_id"]
    list_filter = ["action"]
    list_select_related = ["actor"]

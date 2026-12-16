"""Django admin: EA Admins configure programs and questionnaires here.

Access follows the portal roles instead of per-user Django permissions, so the role
table stays the single source of truth. Every other model is listed read-only, because
changes to those must go through audited code.
"""

from django.contrib import admin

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


@admin.register(Questionnaire)
class QuestionnaireAdmin(ConfigAdmin):
    list_display = ["name", "version", "required", "active", "program_types"]
    list_filter = ["active", "required"]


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

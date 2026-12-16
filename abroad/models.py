"""Database models. Money is always integer cents; see ledger.py for balance rules."""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

MAX_COI_BYTES = 5 * 1024 * 1024


def readable_date(value):
    return f"{value:%b %-d, %Y}"


class Program(models.Model):
    class Type(models.TextChoices):
        INDEPENDENT_TRAVEL = "independent_travel", "Independent travel"
        NON_CREDIT = "non_credit", "Non-credit"
        CREDIT = "credit", "Credit"

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)
    country = models.CharField(max_length=100)
    program_type = models.CharField(max_length=30, choices=Type.choices)
    start_date = models.DateField()
    end_date = models.DateField()
    fee_cents = models.PositiveIntegerField("fee (cents)", help_text="In cents: 125000 = $1,250.00")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["start_date", "code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__gte=F("start_date")),
                name="program_ends_on_or_after_start",
                violation_error_message="The end date cannot be before the start date.",
            )
        ]

    def __str__(self):
        return f"{self.code} {self.name}"


class Questionnaire(models.Model):
    """One version of a questionnaire. The questions of a saved version never change."""

    name = models.CharField(max_length=200)
    version = models.PositiveIntegerField(default=1)
    schema = models.JSONField()
    required = models.BooleanField(default=True)
    active = models.BooleanField(default=True)
    program_types = models.JSONField(default=list, help_text="Program types that need this form.")

    class Meta:
        ordering = ["name", "-version"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "version"], name="unique_questionnaire_version"
            ),
            models.UniqueConstraint(
                fields=["name"], condition=Q(active=True), name="one_active_version_per_name"
            ),
        ]

    def __str__(self):
        return f"{self.name} (v{self.version})"

    def save(self, *args, **kwargs):
        # Old answers must keep the exact questions they were given, so a schema change
        # has to go through forms_dynamic.publish_new_version().
        if not self._state.adding:
            stored = Questionnaire.objects.filter(pk=self.pk).values_list("schema", flat=True)
            if stored and stored[0] != self.schema:
                raise ValidationError("Publish a new version instead of changing the questions.")
        super().save(*args, **kwargs)


class Application(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        UNDER_REVIEW = "under_review", "Under Review"
        APPROVED = "approved", "Approved"
        COMPLETED = "completed", "Completed"
        WITHDRAWN = "withdrawn", "Withdrawn"

    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="applications"
    )
    advisor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="advisee_applications",
    )
    program = models.ForeignKey(Program, on_delete=models.PROTECT, related_name="applications")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    submitted_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "program"], name="one_application_per_student_program"
            )
        ]

    def __str__(self):
        return f"Application {self.pk}"

    @property
    def current_certificate(self):
        """The latest upload is the one that counts; earlier ones are kept as history."""
        # Sorted in Python so a prefetched list is used instead of a new query.
        certificates = sorted(self.certificates.all(), key=lambda c: c.pk)
        return certificates[-1] if certificates else None


class QuestionnaireResponse(models.Model):
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="responses")
    questionnaire = models.ForeignKey(
        Questionnaire, on_delete=models.PROTECT, related_name="responses"
    )
    answers = models.JSONField()
    submitted_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["application", "questionnaire"], name="one_response_per_questionnaire"
            )
        ]

    def __str__(self):
        return f"{self.questionnaire} for application {self.application_id}"


def certificate_path(instance, filename):
    # The student's own file name is not kept: it may contain personal details.
    return f"coi/{instance.application_id}/{uuid.uuid4().hex}.pdf"


def validate_pdf(upload):
    """Checks size and content, because a file name ending in .pdf proves nothing."""
    if upload.size > MAX_COI_BYTES:
        raise ValidationError("The file is larger than 5 MB. Please upload a smaller PDF.")
    upload.seek(0)
    header = upload.read(5)
    upload.seek(0)
    if header != b"%PDF-":
        raise ValidationError("This file is not a PDF. Please upload the certificate as a PDF.")


class InsuranceCertificate(models.Model):
    application = models.ForeignKey(
        Application, on_delete=models.CASCADE, related_name="certificates"
    )
    provider = models.CharField(max_length=200)
    policy_number = models.CharField(max_length=100)
    coverage_start = models.DateField()
    coverage_end = models.DateField()
    file = models.FileField(
        upload_to=certificate_path,
        validators=[FileExtensionValidator(["pdf"]), validate_pdf],
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_certificates",
    )
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(coverage_end__gte=F("coverage_start")),
                name="coverage_ends_on_or_after_start",
                violation_error_message="Coverage cannot end before it starts.",
            )
        ]

    def __str__(self):
        return f"Certificate {self.pk} for application {self.application_id}"

    def coverage_problem(self, program):
        """Plain-language reason this policy does not cover the trip, or "" if it does."""
        if self.coverage_end < program.end_date:
            covered, needed = readable_date(self.coverage_end), readable_date(program.end_date)
            return f"Coverage ends {covered}, before the trip ends {needed}."
        if self.coverage_start > program.start_date:
            covered, needed = readable_date(self.coverage_start), readable_date(program.start_date)
            return f"Coverage starts {covered}, after the trip starts {needed}."
        return ""


class RiskFlag(models.Model):
    class Kind(models.TextChoices):
        MISSING_COI = "missing_coi", "Insurance certificate missing"
        COI_ENDS_EARLY = "coi_ends_early", "Insurance does not cover the whole trip"
        COI_UNVERIFIED = "coi_unverified", "Insurance not verified yet"
        QUESTIONNAIRE_INCOMPLETE = "questionnaire_incomplete", "Questionnaire incomplete"

    application = models.ForeignKey(
        Application, on_delete=models.CASCADE, related_name="risk_flags"
    )
    kind = models.CharField(max_length=30, choices=Kind.choices)
    detail = models.TextField()
    first_detected = models.DateTimeField()
    last_detected = models.DateTimeField()
    last_reminded = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["first_detected", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["application", "kind"],
                condition=Q(resolved_at__isnull=True),
                name="one_open_flag_per_kind",
            )
        ]

    def __str__(self):
        return f"{self.get_kind_display()} on application {self.application_id}"


class AppendOnlyError(Exception):
    """Raised on any attempt to change or delete a ledger entry."""


class LedgerQuerySet(models.QuerySet):
    MESSAGE = "Ledger entries are append-only. Post an ADJUSTMENT entry instead."

    def update(self, **kwargs):
        raise AppendOnlyError(self.MESSAGE)

    def bulk_update(self, *args, **kwargs):
        raise AppendOnlyError(self.MESSAGE)

    def delete(self):
        raise AppendOnlyError(self.MESSAGE)


class LedgerEntry(models.Model):
    """One immutable money movement. Create only through ledger.post_entry()."""

    class Kind(models.TextChoices):
        FEE = "FEE", "Fee"
        DEPOSIT = "DEPOSIT", "Student payment"
        SCHOLARSHIP = "SCHOLARSHIP", "Scholarship"
        REFUND = "REFUND", "Refund to student"
        ADJUSTMENT_UP = "ADJUSTMENT_UP", "Adjustment (student owes more)"
        ADJUSTMENT_DOWN = "ADJUSTMENT_DOWN", "Adjustment (student owes less)"

    application = models.ForeignKey(
        Application, on_delete=models.PROTECT, related_name="ledger_entries"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    amount_cents = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    memo = models.CharField(max_length=300)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="ledger_posts"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = LedgerQuerySet.as_manager()

    class Meta:
        ordering = ["id"]
        verbose_name_plural = "ledger entries"
        constraints = [
            models.CheckConstraint(condition=Q(amount_cents__gt=0), name="ledger_amount_positive")
        ]

    def __str__(self):
        return f"{self.kind} {self.amount_cents} cents on application {self.application_id}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError(LedgerQuerySet.MESSAGE)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError(LedgerQuerySet.MESSAGE)


class AuditLog(models.Model):
    """Who changed what. A blank actor means the nightly job did it."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    action = models.CharField(max_length=50)
    object_type = models.CharField(max_length=50)
    object_id = models.BigIntegerField()
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def __str__(self):
        return f"{self.action} {self.object_type} {self.object_id}"

    @classmethod
    def build(cls, actor, action, obj, before=None, after=None):
        """Unsaved row, for callers that bulk insert."""
        return cls(
            actor=actor,
            action=action,
            object_type=type(obj).__name__,
            object_id=obj.pk,
            before=before,
            after=after,
        )

    @classmethod
    def record(cls, actor, action, obj, before=None, after=None):
        row = cls.build(actor, action, obj, before, after)
        row.save()
        return row

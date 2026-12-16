import pytest
from django.contrib import admin
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import IntegrityError, connection, transaction
from django.db.utils import DatabaseError
from django.utils import timezone

from abroad.ledger import post_entry
from abroad.models import (
    MAX_COI_BYTES,
    AppendOnlyError,
    Application,
    AuditLog,
    InsuranceCertificate,
    LedgerEntry,
    Program,
    Questionnaire,
    QuestionnaireResponse,
    RiskFlag,
)
from abroad.permissions import ROLES

from .factories import (
    PDF_BYTES,
    ApplicationFactory,
    CertificateFactory,
    ProgramFactory,
    QuestionnaireFactory,
    ResponseFactory,
    days_from_now,
    make_admin,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def entry():
    return post_entry(ApplicationFactory(), "FEE", 5000, make_admin(), "Program fee")


def assert_rejected(create):
    with pytest.raises(IntegrityError), transaction.atomic():
        create()


def test_migration_creates_the_four_roles():
    assert set(Group.objects.values_list("name", flat=True)) == set(ROLES)


def test_every_model_is_registered_in_admin():
    for model in (
        Program, Questionnaire, Application, QuestionnaireResponse,
        InsuranceCertificate, RiskFlag, LedgerEntry, AuditLog,
    ):
        assert admin.site.is_registered(model)


def test_program_code_is_unique():
    ProgramFactory(code="A1")
    assert_rejected(lambda: ProgramFactory(code="A1"))


def test_program_cannot_end_before_it_starts():
    assert_rejected(lambda: ProgramFactory(end_date=days_from_now(1)))


def test_one_application_per_student_and_program():
    app = ApplicationFactory()
    assert_rejected(lambda: ApplicationFactory(student=app.student, program=app.program))


def test_one_response_per_application_and_questionnaire():
    response = ResponseFactory()
    assert_rejected(
        lambda: ResponseFactory(
            application=response.application, questionnaire=response.questionnaire
        )
    )


def test_questionnaire_version_is_unique_and_only_one_is_active():
    first = QuestionnaireFactory(name="Health", version=1)
    assert_rejected(lambda: QuestionnaireFactory(name="Health", version=1, active=False))
    assert_rejected(lambda: QuestionnaireFactory(name="Health", version=2))
    first.active = False
    first.save()
    QuestionnaireFactory(name="Health", version=2)


def test_questions_of_a_saved_version_cannot_change():
    questionnaire = QuestionnaireFactory()
    questionnaire.schema = {"fields": []}
    with pytest.raises(ValidationError):
        questionnaire.save()


def test_only_one_open_flag_per_kind_but_resolved_flags_are_kept():
    app, now = ApplicationFactory(), timezone.now()

    def flag(**kwargs):
        return RiskFlag.objects.create(
            application=app, kind="missing_coi", detail="x",
            first_detected=now, last_detected=now, **kwargs,
        )

    flag(resolved_at=now)
    flag()
    assert_rejected(flag)


@pytest.mark.parametrize(
    "file",
    [
        ContentFile(PDF_BYTES, name="coi.docx"),
        ContentFile(b"not really a pdf", name="coi.pdf"),
        ContentFile(b"%PDF-" + b"0" * MAX_COI_BYTES, name="coi.pdf"),
    ],
    ids=["wrong extension", "wrong content", "over 5 MB"],
)
def test_certificate_must_be_a_pdf_up_to_5_mb(file):
    certificate = CertificateFactory.build(application=ApplicationFactory(), file=file)
    with pytest.raises(ValidationError) as error:
        certificate.full_clean()
    assert "file" in error.value.message_dict


def test_certificate_of_exactly_5_mb_is_accepted():
    file = ContentFile(b"%PDF-" + b"0" * (MAX_COI_BYTES - 5), name="coi.pdf")
    CertificateFactory.build(application=ApplicationFactory(), file=file).full_clean()


def test_django_blocks_ledger_update_and_delete(entry):
    entry.amount_cents = 1
    attempts = [
        entry.save,
        entry.delete,
        lambda: LedgerEntry.objects.update(amount_cents=1),
        lambda: LedgerEntry.objects.bulk_update([entry], ["amount_cents"]),
        lambda: LedgerEntry.objects.all().delete(),
    ]
    for attempt in attempts:
        with pytest.raises(AppendOnlyError):
            attempt()
    assert LedgerEntry.objects.get().amount_cents == 5000


@pytest.mark.parametrize(
    "sql",
    ["UPDATE abroad_ledgerentry SET amount_cents = 1", "DELETE FROM abroad_ledgerentry"],
)
def test_postgres_trigger_blocks_raw_sql(entry, sql):
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(sql)
    assert LedgerEntry.objects.get().amount_cents == 5000

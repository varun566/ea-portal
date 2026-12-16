from datetime import timedelta

import factory
from django.contrib.auth.models import Group, User
from django.core.files.base import ContentFile
from django.utils import timezone

from abroad import models
from abroad.permissions import ADVISOR, EA_ADMIN, RISK_OFFICER, STUDENT

PDF_BYTES = b"%PDF-1.4\n% synthetic test certificate\n%%EOF\n"
SCHEMA = {
    "fields": [
        {"name": "contact", "label": "Emergency contact", "type": "text", "required": True},
        {"name": "notes", "label": "Notes", "type": "textarea", "required": False},
    ]
}


def days_from_now(days):
    return timezone.localdate() + timedelta(days=days)


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User
        skip_postgeneration_save = True

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda u: f"{u.username}@example.edu")

    @factory.post_generation
    def groups(self, create, extracted, **kwargs):
        # A user is a student unless make_user() passes another role.
        for name in extracted or [STUDENT]:
            self.groups.add(Group.objects.get(name=name))


def make_user(role, **kwargs):
    return UserFactory(groups=[role], is_staff=role == EA_ADMIN, **kwargs)


def make_student(**kwargs):
    return make_user(STUDENT, **kwargs)


def make_advisor(**kwargs):
    return make_user(ADVISOR, **kwargs)


def make_admin(**kwargs):
    return make_user(EA_ADMIN, **kwargs)


def make_officer(**kwargs):
    return make_user(RISK_OFFICER, **kwargs)


class ProgramFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = models.Program

    code = factory.Sequence(lambda n: f"PRG-{n:03d}")
    name = "Coastal Field Study"
    country = "Portugal"
    program_type = models.Program.Type.INDEPENDENT_TRAVEL
    start_date = factory.LazyFunction(lambda: days_from_now(60))
    end_date = factory.LazyFunction(lambda: days_from_now(80))
    fee_cents = 125_000


class QuestionnaireFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = models.Questionnaire

    name = factory.Sequence(lambda n: f"Questionnaire {n}")
    schema = factory.LazyFunction(lambda: SCHEMA)
    program_types = factory.LazyFunction(lambda: [models.Program.Type.INDEPENDENT_TRAVEL.value])


class ApplicationFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = models.Application

    student = factory.SubFactory(UserFactory)
    program = factory.SubFactory(ProgramFactory)


class ResponseFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = models.QuestionnaireResponse

    application = factory.SubFactory(ApplicationFactory)
    questionnaire = factory.SubFactory(QuestionnaireFactory)
    answers = factory.LazyFunction(lambda: {"contact": "Sample Person", "notes": ""})


class CertificateFactory(factory.django.DjangoModelFactory):
    """Covers the whole trip by default."""

    class Meta:
        model = models.InsuranceCertificate

    application = factory.SubFactory(ApplicationFactory)
    provider = "Sample Travel Cover"
    policy_number = factory.Sequence(lambda n: f"TEST-{n:05d}")
    coverage_start = factory.LazyAttribute(lambda c: c.application.program.start_date)
    coverage_end = factory.LazyAttribute(lambda c: c.application.program.end_date)
    file = factory.LazyFunction(lambda: ContentFile(PDF_BYTES, name="coi.pdf"))

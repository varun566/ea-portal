"""Creates synthetic demo data, then plants a known number of risk gaps.

The same --seed on the same day gives the same data. The list of planted gaps is written
to results/seeded_gaps.csv for scoring only; nothing in the portal reads it.
"""

import csv
import random
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone
from faker import Faker

from abroad.ledger import Kind, post_entry
from abroad.models import (
    Application,
    InsuranceCertificate,
    Program,
    Questionnaire,
    QuestionnaireResponse,
)
from abroad.permissions import ADVISOR, EA_ADMIN, RISK_OFFICER, STUDENT

DEMO_PASSWORD = "demo-only-password"
SAMPLE_PDF = "coi/demo/sample.pdf"
APPLICATIONS = 300
GAPS = {"missing_coi": 15, "coi_ends_early": 10, "questionnaire_incomplete": 15}

PROGRAMS = [
    ("Coastal Archaeology Field Visit", "Portugal", "independent_travel"),
    ("Public Health Service Week", "Costa Rica", "non_credit"),
    ("Independent Thesis Research", "Germany", "independent_travel"),
    ("Choir Performance Tour", "Austria", "non_credit"),
    ("Engineering Conference Travel", "Japan", "independent_travel"),
    ("Language Immersion Short Course", "Spain", "non_credit"),
    ("Museum Archive Research", "Italy", "independent_travel"),
    ("Community Design Workshop", "Ghana", "non_credit"),
    ("Climate Data Collection", "Iceland", "independent_travel"),
    ("Semester Exchange", "South Korea", "credit"),
    ("Laboratory Placement", "Canada", "independent_travel"),
    ("Summer Business Seminar", "Ireland", "credit"),
]


def question(name, label, kind="text", **extra):
    return {"name": name, "label": label, "type": kind, "required": True, **extra}


ACTIVITIES = ["Hiking", "Water sports", "Motor vehicles", "None"]
QUESTIONNAIRES = {
    "Emergency Contact and Lodging": [
        question("emergency_contact", "Emergency contact name"),
        question("phone", "Emergency contact phone"),
        question("lodging", "Where will you stay?", "textarea"),
    ],
    "Health and Safety": [
        question("doctor_visit", "Have you had a travel health visit?", "choice",
                 choices=["Yes", "Scheduled", "No"]),
        question("health_notes", "Anything staff should know?", "textarea", required=False),
        question("nights_away", "How many nights will you be away?", "number"),
    ],
    "Travel Risk Acknowledgement": [
        question("high_risk_activities", "Planned activities", "multichoice", choices=ACTIVITIES),
        question("acknowledge_policy", "I have read the travel policy", "boolean"),
    ],
}


class Command(BaseCommand):
    help = "Creates synthetic demo data with exactly 40 planted risk gaps."

    def add_arguments(self, parser):
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--scale", type=int, default=1, help="10 = 3,000 applications.")
        parser.add_argument("--reset", action="store_true", help="Delete portal data first.")

    @transaction.atomic
    def handle(self, *args, seed, scale, reset, **options):
        if not settings.ALLOW_DEMO_DATA:
            raise CommandError("Demo data is only allowed when DEBUG=1.")
        if reset:
            wipe()
        elif Application.objects.exists() or Program.objects.exists():
            raise CommandError("The database already has data. Use --reset to replace it.")

        self.rng = random.Random(seed)
        self.fake = Faker("en_US")
        self.fake.seed_instance(seed)
        self.today = timezone.localdate()

        self.create_people(APPLICATIONS * scale)
        programs = self.create_programs()
        applications = self.create_applications(programs)
        self.create_paperwork(applications)
        for application in applications:
            self.post_ledger(application)
        gaps = self.plant_gaps(applications, scale)
        write_answer_key(gaps)
        self.stdout.write(
            f"Created {len(applications)} applications, {len(programs)} programs, and "
            f"{len(gaps)} gaps. Sign in as admin, risk, advisor1, or student0001 "
            f"with the password {DEMO_PASSWORD}"
        )

    def create_people(self, student_count):
        # Hash once: hashing is slow by design and every demo account shares the password.
        password = make_password(DEMO_PASSWORD)

        def create(role, usernames, **extra):
            users = User.objects.bulk_create(
                User(
                    username=username,
                    first_name=self.fake.first_name(),
                    last_name=self.fake.last_name(),
                    email=f"{username}@example.edu",
                    password=password,
                    **extra,
                )
                for username in usernames
            )
            Group.objects.get(name=role).user_set.add(*users)
            return users

        self.admin = create(EA_ADMIN, ["admin"], is_staff=True)[0]
        self.officer = create(RISK_OFFICER, ["risk"])[0]
        self.advisors = create(ADVISOR, [f"advisor{n}" for n in range(1, 6)])
        self.students = create(
            STUDENT, [f"student{n:04d}" for n in range(1, student_count + 1)]
        )

    def create_programs(self):
        programs = []
        for number, (name, country, kind) in enumerate(PROGRAMS):
            # One start roughly every 25 days; the last trip still ends within 12 months.
            start = self.today + timedelta(days=30 + number * 25 + self.rng.randrange(20))
            programs.append(
                Program(
                    code=f"EA-{number + 1:03d}",
                    name=name,
                    country=country,
                    program_type=kind,
                    start_date=start,
                    end_date=start + timedelta(days=self.rng.randint(7, 35)),
                    fee_cents=self.rng.randrange(40_000, 450_000, 500),
                )
            )
        return Program.objects.bulk_create(programs)

    def create_applications(self, programs):
        now = timezone.now()
        statuses = [
            Application.Status.SUBMITTED,
            Application.Status.UNDER_REVIEW,
            Application.Status.APPROVED,
        ]
        return Application.objects.bulk_create(
            Application(
                student=student,
                advisor=self.rng.choice(self.advisors),
                program=self.rng.choice(programs),
                status=self.rng.choice(statuses),
                submitted_at=now - timedelta(days=self.rng.randint(1, 60)),
            )
            for student in self.students
        )

    def create_paperwork(self, applications):
        """Makes every application clean: all forms answered, verified full coverage."""
        questionnaires = Questionnaire.objects.bulk_create(
            Questionnaire(
                name=name, schema={"fields": fields}, program_types=Program.Type.values
            )
            for name, fields in QUESTIONNAIRES.items()
        )
        QuestionnaireResponse.objects.bulk_create(
            QuestionnaireResponse(
                application=application,
                questionnaire=questionnaire,
                answers={f["name"]: self.answer(f) for f in questionnaire.schema["fields"]},
            )
            for application in applications
            for questionnaire in questionnaires
        )
        if not default_storage.exists(SAMPLE_PDF):
            body = b"%PDF-1.4\n% Synthetic demo certificate. Not a real policy.\n%%EOF\n"
            default_storage.save(SAMPLE_PDF, ContentFile(body))
        InsuranceCertificate.objects.bulk_create(
            InsuranceCertificate(
                application=application,
                provider=self.rng.choice(["Demo Travel Cover", "Sample Global Insurance"]),
                policy_number=f"TEST-{application.pk:06d}",
                coverage_start=application.program.start_date
                - timedelta(days=self.rng.randint(0, 5)),
                coverage_end=application.program.end_date
                + timedelta(days=self.rng.randint(0, 5)),
                file=SAMPLE_PDF,
                verified_by=self.officer,
                verified_at=timezone.now(),
            )
            for application in applications
        )

    def answer(self, field):
        if field["type"] == "boolean":
            return True
        if field["type"] == "number":
            return self.rng.randint(6, 35)
        if field["type"] == "choice":
            return self.rng.choice(field["choices"])
        if field["type"] == "multichoice":
            return [self.rng.choice(field["choices"])]
        if field["name"] == "emergency_contact":
            return self.fake.name()
        if field["name"] == "phone":
            # 555-0100 to 555-0199 is reserved for fiction.
            return f"(216) 555-01{self.rng.randrange(100):02d}"
        return "Student residence" if field["name"] == "lodging" else ""

    def post_ledger(self, application):
        def post(kind, cents, memo):
            if cents > 0:
                post_entry(application, kind, cents, self.admin, memo)

        fee = application.program.fee_cents
        post(Kind.FEE, fee, "Program fee")
        owed = fee
        if self.rng.random() < 0.25:
            award = self.rng.randint(fee // 10, fee // 2)
            post(Kind.SCHOLARSHIP, award, "Travel scholarship")
            owed -= award

        roll = self.rng.random()
        if roll < 0.05:  # paid too much; some credits are refunded in full, some in part
            extra = self.rng.randint(1_000, 20_000)
            post(Kind.DEPOSIT, owed + extra, "Payment")
            post(Kind.REFUND, self.rng.choice([extra, extra // 2]), "Refund of overpayment")
        elif roll < 0.45:
            post(Kind.DEPOSIT, owed, "Payment in full")
        elif roll < 0.85:
            post(Kind.DEPOSIT, self.rng.randint(5_000, owed), "Deposit")
        # The remaining 15% have not paid yet.

    def plant_gaps(self, applications, scale):
        """Breaks exactly one thing on each of 40 different applications."""
        kinds = [kind for kind, count in GAPS.items() for _ in range(count * scale)]
        chosen = self.rng.sample(applications, len(kinds))
        for application, kind in zip(chosen, kinds, strict=True):
            if kind == "missing_coi":
                application.certificates.all().delete()
            elif kind == "coi_ends_early":
                short_by = timedelta(days=self.rng.randint(1, 6))
                application.certificates.update(
                    coverage_end=application.program.end_date - short_by
                )
            else:
                self.rng.choice(application.responses.order_by("id")).delete()
        return sorted((app.pk, kind) for app, kind in zip(chosen, kinds, strict=True))


def wipe():
    """Empties the portal tables. TRUNCATE is the only way past the append-only trigger."""
    with connection.cursor() as cursor:
        cursor.execute(
            "TRUNCATE abroad_program, abroad_questionnaire, abroad_application, "
            "abroad_questionnaireresponse, abroad_insurancecertificate, abroad_riskflag, "
            "abroad_ledgerentry, abroad_auditlog RESTART IDENTITY"
        )
    User.objects.filter(is_superuser=False).delete()


def write_answer_key(gaps):
    settings.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(settings.RESULTS_DIR / "seeded_gaps.csv", "w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["app_id", "kind"])
        writer.writerows(gaps)

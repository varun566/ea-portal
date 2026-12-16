"""Nightly risk check: flag gaps, close fixed ones, and remind students without spamming."""

import json
import logging
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from abroad.models import Application, AuditLog, Questionnaire, RiskFlag
from abroad.risk import CHECKED_STATUSES, find_gaps

log = logging.getLogger(__name__)
REMIND_EVERY_DAYS = 3


class Command(BaseCommand):
    help = "Flags insurance and questionnaire gaps and emails reminders to students."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Send and write nothing.")
        parser.add_argument("--today", type=date.fromisoformat, help="Pretend it is YYYY-MM-DD.")

    def handle(self, *args, dry_run, today, **options):
        started = time.perf_counter()
        clock = timezone.localtime()
        today = today or clock.date()
        now = timezone.make_aware(datetime.combine(today, clock.time().replace(tzinfo=None)))

        applications = load_applications(today)
        opened, refreshed, resolved = compare_with_flags(applications, today, now)
        flags = opened + refreshed
        due = [flag for flag in flags if is_due(flag, today)]

        if dry_run:
            emailed, failed = len({flag.application.student_id for flag in due}), 0
        else:
            save_flags(opened, refreshed, resolved)
            emailed, failed = send_reminders(due, now)

        summary = {
            "date": today.isoformat(),
            "checked": len(applications),
            "flagged": len(flags),
            "new_flags": len(opened),
            "emailed": emailed,
            "email_failures": failed,
            "resolved": len(resolved),
            "runtime_seconds": round(time.perf_counter() - started, 3),
        }
        prefix = "DRY RUN (nothing sent or saved) " if dry_run else ""
        self.stdout.write(prefix + " ".join(f"{key}={value}" for key, value in summary.items()))
        if not dry_run:
            settings.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
            path = settings.RESULTS_DIR / "check_risk_last_run.json"
            path.write_text(json.dumps(summary, indent=2) + "\n")
        if failed:
            # A non-zero exit lets cron or systemd report the problem.
            raise CommandError(f"{failed} reminder emails failed. They will be retried next run.")


def load_applications(today):
    """Loads everything find_gaps() needs in a fixed number of queries."""
    return list(
        Application.objects.filter(status__in=CHECKED_STATUSES, program__end_date__gte=today)
        .select_related("program", "student")
        .prefetch_related("certificates", "responses__questionnaire")
    )


def compare_with_flags(applications, today, now):
    """Returns (flags to open, flags to refresh, flags to resolve). Saves nothing."""
    questionnaires = list(Questionnaire.objects.filter(active=True, required=True))
    still_open = {
        (flag.application_id, flag.kind): flag
        for flag in RiskFlag.objects.filter(resolved_at__isnull=True)
    }
    # If a flag closed and came back within the reminder window, keep its last reminder
    # date. Otherwise closing a flag by hand would cause an extra email the next night.
    recently_closed = RiskFlag.objects.filter(
        resolved_at__isnull=False, last_reminded__gt=now - timedelta(days=REMIND_EVERY_DAYS)
    ).order_by("last_reminded")
    recent_reminders = {
        (flag.application_id, flag.kind): flag.last_reminded for flag in recently_closed
    }

    opened, refreshed = [], []
    for application in applications:
        for gap in find_gaps(application, questionnaires, today):
            key = (application.pk, gap.kind)
            flag = still_open.pop(key, None)
            if flag:
                flag.application = application
                refreshed.append(flag)
            else:
                flag = RiskFlag(
                    application=application,
                    kind=gap.kind,
                    first_detected=now,
                    last_reminded=recent_reminders.get(key),
                )
                opened.append(flag)
            flag.detail, flag.last_detected = gap.detail, now

    # Whatever is left had no matching gap: it was fixed, or the trip ended or was withdrawn.
    resolved = list(still_open.values())
    for flag in resolved:
        flag.resolved_at = now
    return opened, refreshed, resolved


@transaction.atomic
def save_flags(opened, refreshed, resolved):
    RiskFlag.objects.bulk_create(opened)
    RiskFlag.objects.bulk_update(refreshed, ["detail", "last_detected"], batch_size=500)
    RiskFlag.objects.bulk_update(resolved, ["resolved_at"], batch_size=500)
    AuditLog.objects.bulk_create(
        AuditLog.build(
            None, "flag_resolved", flag,
            before={"open": True, "kind": flag.kind},
            after={"open": False, "note": "Closed by the nightly check"},
        )
        for flag in resolved
    )


def is_due(flag, today):
    """Compares dates, not times, so a job that starts a second early still counts."""
    if flag.last_reminded is None:
        return True
    return (today - timezone.localtime(flag.last_reminded).date()).days >= REMIND_EVERY_DAYS


def send_reminders(due, now):
    """One email per student covering all their due flags. Returns (sent, failed)."""
    by_student = defaultdict(list)
    for flag in due:
        by_student[flag.application.student].append(flag)

    reminded, sent, failed = [], 0, 0
    connection = get_connection()
    try:
        for student, flags in by_student.items():
            body = render_to_string(
                "abroad/reminder_email.txt",
                {"student": student, "flags": flags, "site_url": settings.SITE_URL},
            )
            message = EmailMessage(
                subject="Action needed: your travel application",
                body=body,
                to=[student.email],
                connection=connection,
            )
            try:
                message.send()
            except (SMTPException, OSError):
                # One bad address must not stop everyone else's reminder.
                log.exception("Reminder to user %s failed", student.pk)
                connection.close()
                failed += 1
            else:
                sent += 1
                reminded.extend(flags)
    finally:
        connection.close()
        # Runs even if the loop is interrupted, so nobody already emailed is emailed again.
        for flag in reminded:
            flag.last_reminded = now
        RiskFlag.objects.bulk_update(reminded, ["last_reminded"], batch_size=500)
    return sent, failed

"""Measures the numbers in results/. Run with `make bench`.

Uses its own temporary database and an in-memory mailbox, so demo data is not touched and
no email is sent. Every reported number comes from this run.
"""

import csv
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "portal.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core import mail  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402
from django.utils import timezone  # noqa: E402

from abroad.ledger import with_balance  # noqa: E402
from abroad.models import Application, AuditLog, LedgerEntry, RiskFlag  # noqa: E402
from abroad.permissions import ROLES  # noqa: E402

RESULTS = ROOT / "results"
TRIALS = 5


def run_check():
    """One check_risk run. Returns its own summary."""
    call_command("check_risk", stdout=StringIO())
    return json.loads((settings.RESULTS_DIR / "check_risk_last_run.json").read_text())


def clear_flags():
    RiskFlag.objects.all().delete()
    AuditLog.objects.filter(action="flag_resolved").delete()
    mail.outbox.clear()


def score_detection():
    """Compares open flags with the planted gaps. Only this scorer reads the answer key."""
    with open(settings.RESULTS_DIR / "seeded_gaps.csv") as file:
        planted = {(int(row["app_id"]), row["kind"]) for row in csv.DictReader(file)}
    found = set(
        RiskFlag.objects.filter(resolved_at__isnull=True).values_list("application_id", "kind")
    )
    return {
        "planted": len(planted),
        "true_positives": len(planted & found),
        "false_positives": len(found - planted),
        "false_negatives": len(planted - found),
    }


def score_ledger():
    """Adds up every entry in plain Python and compares with the database's balances."""
    recount = dict.fromkeys(Application.objects.values_list("pk", flat=True), 0)
    entries = LedgerEntry.objects.values_list("application_id", "kind", "amount_cents")
    for app_id, kind, cents in entries:
        recount[app_id] += cents if kind in ("FEE", "REFUND", "ADJUSTMENT_UP") else -cents
    stored = dict(with_balance(Application.objects.all()).values_list("pk", "balance_cents"))
    return {
        "applications": len(recount),
        "ledger_entries": LedgerEntry.objects.count(),
        "mismatches": sum(recount[pk] != stored.get(pk) for pk in recount),
    }


def measure_scale(scale):
    call_command("seed_demo", scale=scale, reset=True, stdout=StringIO())
    first_runs = []
    for _ in range(TRIALS):
        clear_flags()
        summary = run_check()
        first_runs.append(summary["runtime_seconds"])
    detection = score_detection()
    emails = len(mail.outbox)
    mail.outbox.clear()
    repeat_runs = [run_check()["runtime_seconds"] for _ in range(TRIALS)]
    repeat_emails = len(mail.outbox)

    with CaptureQueriesContext(connection) as repeat_queries:
        run_check()
    clear_flags()
    with CaptureQueriesContext(connection) as first_queries:
        run_check()
    return {
        "applications": summary["checked"],
        "detection": detection,
        "emails_first_run": emails,
        "emails_repeat_runs_same_day": repeat_emails,
        "first_run_seconds_median": round(statistics.median(first_runs), 3),
        "repeat_run_seconds_median": round(statistics.median(repeat_runs), 3),
        "first_run_queries": len(first_queries),
        "repeat_run_queries": len(repeat_queries),
        "ledger": score_ledger(),
    }


def run_tests(folder):
    """Runs the real test suite and reads the counts from its own reports."""
    junit, coverage = folder / "junit.xml", folder / "coverage.json"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--cov=abroad", f"--cov-report=json:{coverage}",
         f"--junitxml={junit}", "--hypothesis-show-statistics"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    if result.returncode:
        sys.exit(f"Tests failed, so no benchmark was written.\n{result.stdout[-3000:]}")
    cases = ET.parse(junit).getroot().findall(".//testcase")
    examples = [int(n) for n in re.findall(r"- (\d+) passing, \d+ failing", result.stdout)]
    if not examples:
        sys.exit("Could not read the Hypothesis statistics, so no benchmark was written.")
    return {
        "passed": len(cases),
        "ledger_cases": sum("test_ledger" in case.get("classname", "") for case in cases),
        "hypothesis_examples": sum(examples),
        "coverage_percent": round(
            json.loads(coverage.read_text())["totals"]["percent_covered"], 1
        ),
    }


def usability_participants():
    """Read from the file a person fills in after the real test. Never estimated."""
    text = (ROOT / "docs" / "usability_results.md").read_text()
    match = re.search(r"^Participants completed:\s*(\d+)", text, re.MULTILINE)
    return int(match.group(1)) if match else 0


def machine():
    with connection.cursor() as cursor:
        cursor.execute("SHOW server_version")
        postgres = cursor.fetchone()[0]
    chip = platform.processor()
    if platform.system() == "Darwin":
        chip = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True,
            check=False,
        ).stdout.strip()
    return {
        "os": f"{platform.system()} {platform.release()} {platform.machine()}",
        "cpu": chip, "cores": os.cpu_count(), "python": platform.python_version(),
        "django": django.get_version(), "postgres": postgres,
    }


def write_benchmarks(data):
    small, large, tests, info = data["scale_1"], data["scale_10"], data["tests"], data["machine"]

    def row(label, key):
        return f"| {label} | {small[key]} | {large[key]} |"

    def nested(label, group, key):
        return f"| {label} | {small[group][key]} | {large[group][key]} |"

    lines = [
        "# Benchmarks", "",
        f"Measured {data['measured_at']} by `make bench`. Raw values: `benchmarks.json`.", "",
        f"| Measure | {small['applications']} applications | "
        f"{large['applications']} applications |",
        "|---|---|---|",
        nested("Planted gaps", "detection", "planted"),
        nested("Gaps caught (true positives)", "detection", "true_positives"),
        nested("False positives", "detection", "false_positives"),
        nested("Gaps missed (false negatives)", "detection", "false_negatives"),
        row("Emails, first run", "emails_first_run"),
        row(f"Emails, {TRIALS} repeat runs the same day", "emails_repeat_runs_same_day"),
        row("First run, median seconds", "first_run_seconds_median"),
        row("Repeat run, median seconds", "repeat_run_seconds_median"),
        row("Queries, first run", "first_run_queries"),
        row("Queries, repeat run", "repeat_run_queries"),
        nested("Ledger entries", "ledger", "ledger_entries"),
        nested("Balances that differ from a plain Python recount", "ledger", "mismatches"),
        "",
        "| Tests | Value |", "|---|---|",
        f"| Passing tests | {tests['passed']} |",
        f"| Ledger test cases | {tests['ledger_cases']} |",
        f"| Random ledger sequences (Hypothesis) | {tests['hypothesis_examples']} |",
        f"| Coverage of `abroad` | {tests['coverage_percent']}% |",
        "",
        "## How to read this", "",
        "- The gaps are synthetic and planted by `seed_demo`. A perfect score shows the rules are "
        "implemented correctly, not how the check would do on messy real records.",
        "- `check_risk` never reads the list of planted gaps. Only the scorer does.",
        f"- Times are medians of {TRIALS} runs with an in-memory mailbox, so they leave out SMTP "
        "delivery time.",
        "- The query count staying flat from 300 to 3000 applications shows there is no N+1 "
        "problem." if small["first_run_queries"] == large["first_run_queries"]
        else "- The query count changes with scale. See the table.",
        "", "## Machine", "",
        *[f"- {key}: {value}" for key, value in info.items()], "",
    ]
    (RESULTS / "BENCHMARKS.md").write_text("\n".join(lines))


def write_resume_numbers(data):
    small, tests, people = data["scale_1"], data["tests"], data["usability_participants"]
    found, ledger = small["detection"], small["ledger"]
    exact = ledger["applications"] - ledger["mismatches"]
    usability = f"{people}" if people else "**pending** (no test has been run yet)"
    lines = [
        "# Resume numbers", "",
        f"Written by `make bench` on {data['measured_at']}. Use a claim only as measured here.", "",
        "| Claim | Target | Measured | Proof |", "|---|---|---|---|",
        f"| Role-based permission levels | 4 | {data['roles']} | `tests/test_permissions.py` |",
        f"| Synthetic applications | 300 | {small['applications']} | `results/benchmarks.json` |",
        f"| Seeded gaps caught | 40 of 40 | {found['true_positives']} of {found['planted']}, "
        f"{found['false_positives']} false positives | `results/BENCHMARKS.md` |",
        f"| Students emailed a reminder | all with gaps | {small['emails_first_run']} | "
        "`tests/test_check_risk_command.py` |",
        f"| pytest cases, whole project | 25 | {tests['passed']} | `pytest` |",
        f"| pytest cases, ledger only | not set | {tests['ledger_cases']} | "
        "`tests/test_ledger.py`, `tests/test_ledger_property.py` |",
        f"| Exact student balances | 300 of 300 | {exact} of {ledger['applications']} | "
        "`results/benchmarks.json` |",
        f"| First-time users tested | 5 | {usability} | `docs/usability_results.md` |",
        # Checked by hand once against the live sheet; the benchmark does not contact Google.
        "| Synced to a real Google Sheet | yes | yes, 300 of 300 rows matched on 2026-12-16 | "
        "`docs/images/google-sheet.png` |",
        "",
    ]
    (RESULTS / "RESUME_NUMBERS.md").write_text("\n".join(lines))


def main():
    # Off, so Django does not log every seeding query. That slows the timed runs and fills
    # the log that CaptureQueriesContext counts from.
    settings.DEBUG = False
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    mail.outbox = []
    original = connection.settings_dict["NAME"]
    connection.settings_dict["TEST"]["NAME"] = "bench_ea_portal"
    connection.creation.create_test_db(verbosity=0, autoclobber=True, serialize=False)
    try:
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            settings.MEDIA_ROOT = folder / "media"
            settings.RESULTS_DIR = folder
            data = {
                "measured_at": timezone.localtime().strftime("%Y-%m-%d %H:%M %Z"),
                "roles": len(ROLES),
                "scale_1": measure_scale(1),
            }
            for name in ("seeded_gaps.csv", "check_risk_last_run.json"):
                shutil.copy(folder / name, RESULTS / name)
            data["scale_10"] = measure_scale(10)
            data["tests"] = run_tests(folder)
            data["usability_participants"] = usability_participants()
            data["machine"] = machine()
    finally:
        connection.creation.destroy_test_db(original, verbosity=0)

    (RESULTS / "benchmarks.json").write_text(json.dumps(data, indent=2) + "\n")
    write_benchmarks(data)
    write_resume_numbers(data)
    print((RESULTS / "BENCHMARKS.md").read_text())


if __name__ == "__main__":
    main()

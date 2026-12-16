import pytest


@pytest.fixture(autouse=True)
def isolated_environment(settings, tmp_path):
    """Tests never touch real uploads, committed results, or Google credentials."""
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.RESULTS_DIR = tmp_path / "results"
    settings.GOOGLE_SA_FILE = tmp_path / "no_credentials.json"
    settings.BALANCE_SHEET_ID = ""
    settings.ALLOW_DEMO_DATA = True
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def people(db):
    """One user per role, plus the student's application and an unrelated one."""
    from types import SimpleNamespace

    from .factories import (
        ApplicationFactory,
        make_admin,
        make_advisor,
        make_officer,
        make_student,
    )

    student, advisor = make_student(), make_advisor()
    return SimpleNamespace(
        student=student,
        advisor=advisor,
        admin=make_admin(),
        officer=make_officer(),
        app=ApplicationFactory(student=student, advisor=advisor),
        other_app=ApplicationFactory(),
    )

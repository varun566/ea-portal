import pytest

from portal.settings import parse_database_url


def test_parse_database_url_decodes_credentials():
    parsed = parse_database_url("postgres://me:p%40ss@db.example.edu:6000/portal")
    assert (parsed["USER"], parsed["PASSWORD"]) == ("me", "p@ss")
    assert (parsed["HOST"], parsed["PORT"], parsed["NAME"]) == (
        "db.example.edu", "6000", "portal",
    )


@pytest.mark.django_db
def test_admin_login_page_loads(client):
    assert client.get("/admin/login/").status_code == 200

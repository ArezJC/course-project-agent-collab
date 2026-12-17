from http.cookies import SimpleCookie

import httpx
import pytest

from app.config import Settings


@pytest.mark.parametrize("suffix", ["_demo", "_TEST"])
def test_production_rejects_nonproduction_database(monkeypatch, suffix):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_ORIGIN", "https://example.invalid")
    monkeypatch.setenv("APP_SESSION_SECRET", "local-test-only-" * 3)
    monkeypatch.setenv("DATABASE_URL", f"mysql+pymysql://example:example@localhost/course{suffix}")
    with pytest.raises(ValueError, match="production cannot use"):
        Settings.from_env()

def configure(monkeypatch, mode, origin, database):
    monkeypatch.setenv("APP_ENV", mode)
    monkeypatch.setenv("APP_ORIGIN", origin)
    monkeypatch.setenv("APP_SESSION_SECRET", "local-test-only-" * 3)
    monkeypatch.setenv("DATABASE_URL", f"mysql+pymysql://example:example@localhost/{database}")
    return Settings.from_env()


@pytest.mark.parametrize(
    ("mode", "origin", "database", "name", "secure"),
    [
        ("local_demo", "http://127.0.0.1:8080", "course_demo", "course_session_8080", False),
        ("test", "http://127.0.0.1:8081", "course_test", "course_session_8081", False),
        ("test", "http://localhost", "course_test", "course_session_80", False),
        ("test", "http://[::1]:9090", "course_test", "course_session_9090", False),
        ("test", "https://localhost", "course_test", "course_session_443", True),
        ("test", "https://localhost:8443", "course_test", "course_session_8443", True),
        ("production", "https://example.invalid", "course", "course_session", True),
        ("production", "https://example.invalid:8443", "course", "course_session", True),
    ],
)
def test_cookie_name_uses_effective_port_only_in_nonproduction(monkeypatch, mode, origin, database, name, secure):
    settings = configure(monkeypatch, mode, origin, database)
    assert settings.session_cookie_name == name
    assert settings.secure_cookie is secure


@pytest.mark.parametrize("origin", [
    "http://127.0.0.1:0",
    "http://127.0.0.1:65536",
    "http://127.0.0.1:not-a-port",
    "http://127.0.0.1:",
])
def test_invalid_origin_ports_are_rejected(monkeypatch, origin):
    with pytest.raises(ValueError, match="APP_ORIGIN must have a valid port"):
        configure(monkeypatch, "test", origin, "course_test")


def test_local_session_names_can_coexist_in_one_cookie_jar(monkeypatch):
    first = configure(monkeypatch, "test", "http://127.0.0.1:8080", "course_test")
    second = configure(monkeypatch, "test", "http://127.0.0.1:8081", "course_test")
    jar = httpx.Cookies()
    jar.set(first.session_cookie_name, "fixture-a", domain="127.0.0.1", path="/")
    jar.set(second.session_cookie_name, "fixture-b", domain="127.0.0.1", path="/")

    # A shared host may send both cookies to both ports. Each app looks up its own name.
    for settings, expected in [(first, "fixture-a"), (second, "fixture-b")]:
        request = httpx.Request("GET", f"{settings.origin}/api/auth/me")
        jar.set_cookie_header(request)
        cookies = SimpleCookie(request.headers["cookie"])
        assert cookies[settings.session_cookie_name].value == expected

    jar.delete(first.session_cookie_name, domain="127.0.0.1", path="/")
    assert jar.get(second.session_cookie_name) == "fixture-b"


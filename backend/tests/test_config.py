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

import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def _test_credentials(monkeypatch):
    """The repo ships no default secrets, so tests bring their own."""
    monkeypatch.setattr(settings, "auth_secret", "test-secret-for-pytest-only-0123456789abcdef")
    monkeypatch.setattr(settings, "admin_password", "test-admin-password")

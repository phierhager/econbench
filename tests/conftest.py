import pytest


@pytest.fixture(autouse=True)
def isolated_login_protection(monkeypatch):
    from econbench import auth
    from econbench.login_security import LoginLimiter, PasswordVerifier

    monkeypatch.setattr(auth, "login_limiter", LoginLimiter())
    monkeypatch.setattr(auth, "password_verifier", PasswordVerifier())

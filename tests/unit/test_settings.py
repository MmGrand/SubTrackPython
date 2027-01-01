import os
import subprocess
import sys


def test_production_requires_secret() -> None:
    env = {**os.environ, "DJANGO_SECRET_KEY": ""}
    result = subprocess.run(
        [sys.executable, "-c", "import config.settings.production"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY must be set" in result.stderr


def test_production_security_settings() -> None:
    env = {
        **os.environ,
        "DJANGO_SECRET_KEY": "test-key-" * 8,
        "DJANGO_ALLOWED_HOSTS": "example.test",
        "POSTGRES_DB": "subtrack",
        "POSTGRES_USER": "subtrack",
        "POSTGRES_PASSWORD": "test-password",
        "POSTGRES_HOST": "db",
        "EMAIL_HOST": "smtp.example.test",
        "EMAIL_HOST_USER": "email",
        "EMAIL_HOST_PASSWORD": "test-password",
        "DEFAULT_FROM_EMAIL": "noreply@example.test",
        "DJANGO_TRUST_PROXY": "0",
        "DJANGO_HSTS_SECONDS": "0",
    }
    script = (
        "from config.settings import production as s; "
        "assert not s.DEBUG; "
        "from django.conf import settings; "
        "settings.configure(**{k:v for k,v in vars(s).items() if k.isupper()}); "
        "assert settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE; "
        "assert settings.LANGUAGE_COOKIE_SECURE and settings.SESSION_COOKIE_HTTPONLY; "
        "assert settings.SESSION_COOKIE_SAMESITE == settings.CSRF_COOKIE_SAMESITE == 'Lax'; "
        "assert settings.SECURE_PROXY_SSL_HEADER is None; "
        "assert s.SECURE_SSL_REDIRECT and s.EMAIL_USE_TLS; "
        "assert s.ALLOWED_HOSTS == ['example.test']; "
        "assert s.SECURE_HSTS_SECONDS == 0; "
        "assert s.DATABASES['default']['ENGINE'] == 'django.db.backends.postgresql'"
    )
    subprocess.run([sys.executable, "-c", script], env=env, check=True)
    env["DJANGO_TRUST_PROXY"] = "1"
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from config.settings import production as s; "
            "assert s.SECURE_PROXY_SSL_HEADER == ('HTTP_X_FORWARDED_PROTO', 'https')",
        ],
        env=env,
        check=True,
    )

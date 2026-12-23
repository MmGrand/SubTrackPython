import secrets

from .base import *

SECRET_KEY = secrets.token_urlsafe(64)
ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

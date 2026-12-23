from .base import *

DEBUG = True
SECRET_KEY = required_env("DJANGO_SECRET_KEY")
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]")
DATABASES["default"]["PASSWORD"] = required_env("POSTGRES_PASSWORD")

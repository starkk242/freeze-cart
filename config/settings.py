import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Defaults are for local development. The Docker image sets DJANGO_DEBUG=0, and
# then a missing secret key stops the process instead of falling back.
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
SECRET_KEY = "dev-only-not-a-secret" if DEBUG else os.environ["DJANGO_SECRET_KEY"]
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = ["rest_framework", "drf_spectacular", "shop", "returns"]
MIDDLEWARE = [
    "config.health.health_middleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
# No CSRF middleware: there are no cookies or sessions to forge a request with.
# W005 and W021 ask for HSTS on every subdomain, which is not this app's decision.
SILENCED_SYSTEM_CHECKS = ["security.W003", "security.W005", "security.W021"]

# The endpoint trusts the caller's clock, so turn it off on a public deployment.
EXPIRE_ENDPOINT = os.environ.get("EXPIRE_ENDPOINT", "1") == "1"

# Set DJANGO_HTTPS=1 behind a TLS proxy that overwrites X-Forwarded-Proto.
if os.environ.get("DJANGO_HTTPS") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    # Browsers remember this, so start short; raise it once HTTPS is proven.
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "3600"))

ROOT_URLCONF = "config.urls"
# Only the Swagger page needs templates.
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}]
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "shop"),
        "USER": os.environ.get("POSTGRES_USER", "shop"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "shop"),
        "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.environ.get("POSTGRES_PORT", "5433"),
        # Reuse connections in production. runserver starts a thread per
        # connection, so there it would only leak them.
        "CONN_MAX_AGE": 0 if DEBUG else 60,
        "CONN_HEALTH_CHECKS": True,
        # A request stuck behind a row lock gives up with a 503 instead of
        # tying up a worker for good.
        # Web servers also set POSTGRES_STATEMENT_TIMEOUT_MS; imports, training
        # and migrations may run long.
        "OPTIONS": {
            "connect_timeout": 5,
            "options": "-c lock_timeout=5000 -c idle_in_transaction_session_timeout=60000"
            f" -c statement_timeout={int(os.environ.get('POSTGRES_STATEMENT_TIMEOUT_MS', '0'))}",
        },
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Trained model artifacts. Must be storage every app server can read.
MODEL_DIR = Path(os.environ.get("MODEL_DIR", BASE_DIR / "artifacts"))

USE_TZ = True
TIME_ZONE = "UTC"

# Django's default only mails errors to ADMINS when DEBUG is off.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"line": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"stderr": {"class": "logging.StreamHandler", "formatter": "line"}},
    "root": {"handlers": ["stderr"], "level": "INFO"},
    "loggers": {"django": {"handlers": [], "level": "INFO", "propagate": True}},
}

# Customer accounts are out of scope, so there is no authentication.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["config.parsers.SafeJSONParser"],
    "EXCEPTION_HANDLER": "config.errors.exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Freeze the cart",
    "DESCRIPTION": 'Every error answers `{"error": "<code>"}`.',
    "VERSION": "1.0.0",
    "SCHEMA_PATH_PREFIX": "/api/",  # group endpoints by what follows it
    "SERVE_INCLUDE_SCHEMA": False,
}

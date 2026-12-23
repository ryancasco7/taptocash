"""Environment-driven configuration classes for TapCash."""

import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()


def _bool_env(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


class BaseConfig:
    APP_NAME = os.getenv("APP_NAME", "TapCash")
    APP_URL = os.getenv("APP_URL", "http://localhost:5000").rstrip("/")
    TIMEZONE = os.getenv("TIMEZONE", "Asia/Manila")

    SECRET_KEY = os.getenv("SECRET_KEY") or "dev-only-insecure-key-override-in-env"
    TAP_SIGNING_SECRET = os.getenv("TAP_SIGNING_SECRET") or "dev-only-tap-signing-key"
    WEBHOOK_SIGNING_SECRET = os.getenv("WEBHOOK_SIGNING_SECRET") or "dev-only-webhook-key"

    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///tapcash_dev.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    REDIS_URL = os.getenv("REDIS_URL", "")
    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/1")
    CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/2")
    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True

    # Trust exactly the number of reverse proxies you operate.
    PROXY_FIX_X_FOR = int(os.getenv("PROXY_FIX_X_FOR", "1"))
    PROXY_FIX_X_PROTO = int(os.getenv("PROXY_FIX_X_PROTO", "1"))

    SESSION_COOKIE_HTTPONLY = _bool_env("SESSION_COOKIE_HTTPONLY", True)
    SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = _bool_env("SESSION_COOKIE_SECURE", False)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    PERMANENT_SESSION_LIFETIME = timedelta(
        minutes=int(os.getenv("PERMANENT_SESSION_LIFETIME_MINUTES", "120"))
    )

    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    MAIL_SERVER = os.getenv("MAIL_SERVER", "")
    MAIL_PORT = int(os.getenv("MAIL_PORT", "587"))
    MAIL_USE_TLS = _bool_env("MAIL_USE_TLS", True)
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER", "no-reply@tapcash.example")

    GCASH_PROVIDER_ENABLED = _bool_env("GCASH_PROVIDER_ENABLED", False)
    GCASH_PROVIDER_NAME = os.getenv("GCASH_PROVIDER_NAME", "unconfigured")
    GCASH_API_BASE_URL = os.getenv("GCASH_API_BASE_URL", "")
    GCASH_API_KEY = os.getenv("GCASH_API_KEY", "")
    GCASH_API_SECRET = os.getenv("GCASH_API_SECRET", "")
    GCASH_WEBHOOK_SECRET = os.getenv("GCASH_WEBHOOK_SECRET", "")

    MAYA_PROVIDER_ENABLED = _bool_env("MAYA_PROVIDER_ENABLED", False)
    MAYA_PROVIDER_NAME = os.getenv("MAYA_PROVIDER_NAME", "unconfigured")
    MAYA_API_BASE_URL = os.getenv("MAYA_API_BASE_URL", "")
    MAYA_API_KEY = os.getenv("MAYA_API_KEY", "")
    MAYA_API_SECRET = os.getenv("MAYA_API_SECRET", "")
    MAYA_WEBHOOK_SECRET = os.getenv("MAYA_WEBHOOK_SECRET", "")

    ADS_ENABLED = _bool_env("ADS_ENABLED", False)
    ENABLE_DEMO_SEED = _bool_env("ENABLE_DEMO_SEED", False)
    ADMIN_MFA_REQUIRED = True


class DevelopmentConfig(BaseConfig):
    DEBUG = True
    SESSION_COOKIE_SECURE = False
    ADMIN_MFA_REQUIRED = _bool_env("ADMIN_MFA_REQUIRED", False)


class TestingConfig(BaseConfig):
    TESTING = True
    DEBUG = False
    SQLALCHEMY_DATABASE_URI = os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")
    WTF_CSRF_ENABLED = True
    RATELIMIT_ENABLED = False
    RATELIMIT_STORAGE_URI = "memory://"
    SESSION_COOKIE_SECURE = False
    SERVER_NAME = "localhost"
    ADMIN_MFA_REQUIRED = True
    ENABLE_DEMO_SEED = False


class ProductionConfig(BaseConfig):
    DEBUG = False
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True
    ADMIN_MFA_REQUIRED = True
    ENABLE_DEMO_SEED = False

    @classmethod
    def validate(cls) -> None:
        """Fail closed when production secrets or infrastructure are unsafe."""
        required = (
            "SECRET_KEY",
            "TAP_SIGNING_SECRET",
            "WEBHOOK_SIGNING_SECRET",
            "DATABASE_URL",
            "REDIS_URL",
        )
        missing = [name for name in required if not os.getenv(name, "").strip()]
        if missing:
            raise RuntimeError(
                "Missing required production environment variables: "
                + ", ".join(missing)
            )

        for name in ("SECRET_KEY", "TAP_SIGNING_SECRET", "WEBHOOK_SIGNING_SECRET"):
            value = os.environ[name].strip()
            lowered = value.lower()
            if len(value) < 32 or any(
                marker in lowered
                for marker in ("dev-only", "change-me", "replace-with", "example")
            ):
                raise RuntimeError(
                    f"{name} must be a unique secret containing at least 32 characters."
                )

        database_url = os.environ["DATABASE_URL"].strip().lower()
        if database_url.startswith("sqlite"):
            raise RuntimeError("Production DATABASE_URL must use a server database, not SQLite.")

        if os.getenv("ENABLE_DEMO_SEED", "").strip().lower() in {"1", "true", "yes", "on"}:
            raise RuntimeError("ENABLE_DEMO_SEED must be disabled in production.")


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}

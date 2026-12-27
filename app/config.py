"""Application settings, read from environment variables with sensible local defaults.

Using one place for config means the database URL, Redis URL and JWT secret are
not scattered through the code. In a real deployment these come from the
environment; for local dev the defaults below match the docker/Memurai setup.
"""
import os

from dotenv import load_dotenv

load_dotenv()  # read .env if present; real environment variables win


class Settings:
    # Postgres: the +asyncpg driver is what makes the connection async.
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:pass@localhost:5432/routepulse",
    )
    # Redis: OTP storage, JWT logout blacklist, live-tracking pub/sub, Celery broker.
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    # JWT signing. Change the secret in any real environment.
    SECRET_KEY: str = os.getenv("SECRET_KEY", "change-this-to-a-long-random-string")
    ALGORITHM: str = "HS256"
    TOKEN_EXPIRE_MINUTES: int = int(os.getenv("TOKEN_EXPIRE_MINUTES", "60"))

    # OTP settings.
    OTP_TTL_SECONDS: int = 300      # code is valid for 5 minutes
    OTP_MAX_ATTEMPTS: int = 3       # wrong tries allowed before the code dies


    # The first admin account is created from these on startup.
    ADMIN_EMAIL: str = os.getenv("ADMIN_EMAIL", "admin@routepulse.com")
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "admin12345")

    # Email. With no SMTP_HOST, emails are printed to the console instead.
    SMTP_HOST: str = os.getenv("SMTP_HOST", "")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    EMAIL_FROM: str = os.getenv("EMAIL_FROM", "noreply@routepulse.com")

    # "celery" queues emails; "sync" sends them inside the request.
    # sync exists only so the benchmark can compare the two.
    NOTIFY_MODE: str = os.getenv("NOTIFY_MODE", "celery")


settings = Settings()

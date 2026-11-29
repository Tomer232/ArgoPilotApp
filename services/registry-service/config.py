"""Service settings, read once at startup from .env (environment variables win)."""

import sys
from pathlib import Path

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

# The service folder: .env lives here, whatever folder uvicorn is started from.
SERVICE_DIR = Path(__file__).parent


class Settings(BaseSettings):
    """Every setting the registry needs. A field with no default is required."""

    model_config = SettingsConfigDict(env_file=SERVICE_DIR / ".env")

    database_url: str
    # The plot photo bucket and its region. No access key here: boto3 finds the
    # credentials itself (~/.aws/credentials on a laptop, the IAM role on EC2).
    # Optional: without a bucket the photo routes answer 503, everything else works.
    # No region: boto3 uses its own default (AWS_DEFAULT_REGION, ~/.aws/config).
    aws_s3_bucket: str | None = None
    aws_region: str | None = None


def load_settings() -> Settings:
    """Read the settings, or stop the service now with one clear line."""
    try:
        return Settings()
    except ValidationError:
        print(
            "Missing required setting DATABASE_URL. Copy .env.example to .env and fill it in.",
            file=sys.stderr,
        )
        sys.exit(1)


settings = load_settings()

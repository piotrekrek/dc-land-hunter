"""Runtime settings, read from environment variables (and an optional `.env` file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DCLH_", env_file=".env", extra="ignore")

    database_url: str = Field(
        default="postgresql+psycopg://dclh:dclh@localhost:5432/dclh",
        validation_alias="DATABASE_URL",
    )
    config_dir: Path = REPO_ROOT / "config"
    data_dir: Path = REPO_ROOT / "data"
    # Contact address sent in the User-Agent of every outgoing request (politeness rule, brief section 4).
    # Set it in .env; it is deliberately not hard-coded because the repository is public.
    contact_email: str = "unset@example.invalid"
    user_agent_product: str = "DCLandHunter/0.1"
    # How long one powiat's search may keep asking the Rejestr Urbanistyczny, and how many requests in a row
    # may fail (5xx, timeout) before it stops. Zoning then stays "unknown" for that run (`sources/ru.py`).
    ru_budget_s: float = Field(default=35 * 60, gt=0)
    ru_max_consecutive_failures: int = Field(default=15, ge=1)
    # Cloudflare R2 (S3 API) holds raw snapshots and database dumps; `data/raw` is then only a bounded cache.
    # All four must be set to switch it on; without them everything stays on the local disk (`r2.py`).
    r2_endpoint: str | None = None  # https://<account>.eu.r2.cloudflarestorage.com
    r2_bucket: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: SecretStr | None = None
    # Size cap of the local copy of raw objects (LRU). Objects not yet confirmed in R2 are never evicted.
    r2_cache_gb: float = Field(default=2.0, ge=0)
    # Where users reach the app, e.g. https://dclh.example (no trailing slash). Setting it switches on the
    # Claude connector (MCP server and OAuth endpoints, PLAN.md "Claude connector"); empty leaves it off.
    public_url: str | None = None

    @field_validator("public_url")
    @classmethod
    def _clean_public_url(cls, value: str | None) -> str | None:
        value = (value or "").strip().rstrip("/")
        if value and not value.startswith(("https://", "http://")):
            raise ValueError("DCLH_PUBLIC_URL must start with https:// (or http:// for localhost)")
        return value or None

    @field_validator("r2_endpoint", "r2_bucket", "r2_access_key_id", "r2_secret_access_key", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """Compose passes unset variables as empty strings."""
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def r2_enabled(self) -> bool:
        return all((self.r2_endpoint, self.r2_bucket, self.r2_access_key_id, self.r2_secret_access_key))

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def user_agent(self) -> str:
        return f"{self.user_agent_product} (+mailto:{self.contact_email})"


@lru_cache
def get_settings() -> Settings:
    return Settings()

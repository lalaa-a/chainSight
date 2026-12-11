"""Process configuration from CHAINSIGHT_* environment variables (backend-design §15).

Per-project values (retention, settle window, scope patterns) live in the database,
not here.
"""

from functools import lru_cache
from ipaddress import ip_network
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CHAINSIGHT_", extra="ignore")

    database_url: str
    db_pool_size: int = Field(10, ge=1)
    db_max_overflow: int = Field(10, ge=0)
    env: Literal["production", "development"] = "production"
    log_level: str = "INFO"
    public_ingest_url: str
    # NoDecode: read the variable as a plain comma-separated string, not JSON.
    allowed_origins: Annotated[list[str], NoDecode]
    cookie_secure: bool = True
    # Peers whose X-Forwarded-For is believed (the dashboard BFF), for per-IP login throttling:
    # addresses or CIDR ranges (a container network, whose addresses change between starts).
    trusted_proxy_ips: Annotated[list[str], NoDecode] = []
    session_idle_ttl_s: int = Field(43200, ge=60)
    session_absolute_ttl_s: int = Field(604800, ge=60)
    key_cache_ttl_s: int = Field(10, ge=0)
    ingest_rps_per_key: int = Field(20, ge=1)
    ingest_events_per_s_per_key: int = Field(2000, ge=1)
    ingest_events_per_s_per_project: int = Field(5000, ge=1)
    max_batch_bytes_gzip: int = Field(524288, ge=1024)
    max_batch_bytes_raw: int = Field(4194304, ge=1024)
    worker_poll_interval_ms: int = Field(1000, ge=10)
    worker_batch_size: int = Field(10, ge=1)
    worker_concurrency: int = Field(4, ge=1)
    job_lease_s: int = Field(120, ge=1)
    job_max_attempts: int = Field(5, ge=1)
    settle_quiet_s: int = Field(120, ge=1)
    settle_max_age_s: int = Field(900, ge=1)
    default_retention_days: int = Field(14, ge=1, le=365)
    default_settle_after_s: int = Field(10, ge=2, le=300)
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None
    metrics_enabled: bool = True

    @field_validator("allowed_origins", "trusted_proxy_ips", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value

    @field_validator("trusted_proxy_ips")
    @classmethod
    def _check_proxies(cls, value: list[str]) -> list[str]:
        for entry in value:
            ip_network(entry, strict=False)  # ValueError names the bad entry; refuse to start on it
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # required values come from the environment

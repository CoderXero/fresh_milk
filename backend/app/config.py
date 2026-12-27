"""Application configuration via pydantic-settings (SPEC §3)."""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "prod"
    app_base_path: str = ""          # routers mounted at root (auth/reports/etc.)
    cors_origins: str = "*"

    # PostgreSQL (SPEC §3: postgresql+asyncpg://farm:farm@db:5432/farm)
    database_url: str = "postgresql+asyncpg://farm:farm@localhost:5432/farm"

    # OIDC (SPEC §1.1)
    oidc_issuer: str = "https://iam.zambeziblue.com"
    oidc_discovery_url: str = "https://iam.zambeziblue.com/.well-known/openid-configuration"
    oidc_client_id: str = "farm-app"
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = "http://localhost:8095/auth/callback"
    oidc_scopes: str = "openid profile email farm.worker"
    session_cookie_secure: bool = True
    session_ttl_hours: int = 8

    # Optional dev bypass (no IdP needed): when true, /auth/me returns a fixed
    # principal. Intended for LAN demos / smoke tests; keep false in prod.
    dev_auth: bool = False
    dev_auth_scopes: str = "farm.admin farm.worker"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
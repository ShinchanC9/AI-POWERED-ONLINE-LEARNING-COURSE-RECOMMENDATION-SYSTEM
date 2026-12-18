"""Settings for the Big Data tooling. Secrets come only from the environment / .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class BigDataSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    # Read-only use: the application role is enough to export references.
    database_url: SecretStr
    data_dir: Path = PROJECT_ROOT / "data"
    artifacts_dir: Path = PROJECT_ROOT / "artifacts"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def bigdata_artifacts(self) -> Path:
        return self.artifacts_dir / "bigdata"


@lru_cache
def get_settings() -> BigDataSettings:
    return BigDataSettings()

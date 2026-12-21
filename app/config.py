"""Application configuration powered by pydantic-settings."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for DataLens API."""

    model_config = SettingsConfigDict(env_prefix="DATALENS_", case_sensitive=False)

    app_name: str = "DataLens API"
    app_version: str = "1.1.0"
    data_dir: Path = Path(__file__).resolve().parent.parent / "data"
    samples_dir: Path = Path(__file__).resolve().parent.parent / "samples"
    max_upload_bytes: int = 20 * 1024 * 1024  # 20 MB
    preview_default_rows: int = 10
    max_anomalies_returned: int = 200
    cors_origins: str = "*"
    api_key: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["*"]


settings = Settings()

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    project_root: Path = ROOT
    raw_dir: Path = ROOT / "data" / "raw"
    processed_dir: Path = ROOT / "data" / "processed"
    store_path: Path = ROOT / "data" / "store" / "ehr.db"
    chroma_dir: Path = ROOT / "data" / "chroma"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-3-5-haiku-latest"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"


def get_settings() -> Settings:
    return Settings()

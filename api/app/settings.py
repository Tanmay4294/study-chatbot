from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str
    jwt_secret: SecretStr = Field(min_length=32)
    jwt_issuer: str = "research-workspace"
    jwt_audience: str = "research-workspace-web"
    access_ttl_min: int = Field(default=60, gt=0)
    cookie_secure: bool = False
    redis_url: str = "redis://redis:6379/0"
    file_root: str = "/data/files"
    max_upload_mb: int = 25
    embed_model: str = "BAAI/bge-small-en-v1.5"
    embed_dim: int = Field(default=384, ge=384, le=384)
    abstain_threshold: float = -0.17826053500175476
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    llm_provider: str = "fake"
    llm_model: str = ""
    llm_api_key: SecretStr = SecretStr("")
    stt_provider: str = "fake"
    tts_provider: str = "fake"
    ocr_provider: str = "tesseract"
    daily_llm_token_budget: int = 200000

settings = Settings()




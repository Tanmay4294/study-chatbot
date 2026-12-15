from pydantic import Field, SecretStr, model_validator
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
    daily_site_builds: int = Field(default=10, ge=0)
    daily_uploads: int = Field(default=30,ge=0)
    max_upload_mb: int = 25
    embed_model: str = "BAAI/bge-small-en-v1.5"
    embed_dim: int = Field(default=384, ge=384, le=384)
    abstain_threshold: float = 1.016395092010498
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    llm_provider: str = "fake"
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")

    @property
    def uses_remote_llm(self):
        return self.llm_provider in (
            "openai",
            "gemini",
            "anthropic",
            "openai_compatible",
        )

    @property
    def chat_endpoint(self):
        if self.llm_base_url:
            return self.llm_base_url.rstrip("/") + "/chat/completions"
        return {
            "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            "openai": "https://api.openai.com/v1/chat/completions",
        }[self.llm_provider]

    @model_validator(mode="after")
    def validate_llm(self):
        if self.uses_remote_llm and not self.llm_model.strip():
            raise ValueError(
                "LLM_MODEL must be set when a model provider is selected"
            )
        if self.llm_provider == "openai_compatible" and not self.llm_base_url.strip():
            raise ValueError(
                "LLM_BASE_URL must be set when LLM_PROVIDER=openai_compatible"
            )
        return self

    stt_provider: str = "pocketsphinx"
    tts_provider: str = "espeak"
    daily_tts_chars: int = Field(default=50000, ge=0)
    audio_max_seconds: int = Field(default=600, gt=0, le=3600)
    audio_max_segments: int = Field(default=60, ge=4, le=60)
    ocr_provider: str = "tesseract"
    daily_llm_token_budget: int = 200000

settings = Settings()




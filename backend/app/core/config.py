from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables with zero-API local defaults."""

    DATABASE_URL: str = "sqlite:///./vaultsim_local.db"
    REDIS_URL: str = "redis://localhost:6379"

    # External APIs disabled by default: VaultSim runs locally via fine-tuned PyTorch SLM + LangChain.
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"
    ENABLE_LLM_REASONING: bool = False
    USE_EXTERNAL_API_FOR_SANITIZATION: bool = False

    SLM_BACKEND: str = "finetuned_pytorch_slm"
    HARNESS_ENCRYPTION_SECRET: str = ""
    COMPUTER_WORKSPACE_ROOT: str = ""

    SESSION_TIMEOUT_MINUTES: int = 30
    MAX_REQUESTS_PER_MINUTE: int = 5

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        extra="ignore",
    )


settings = Settings()

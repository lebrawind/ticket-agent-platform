from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "ticket-agent-platform"
    app_version: str = "0.1.0"

    database_url: str = "sqlite:///./data/agent.db"
    checkpointer_path: str = "./data/checkpoints.sqlite"
    redis_url: str = "redis://localhost:6379/0"

    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-chat"
    agent_mode: str = "fake"  # fake | live

    auth_secret: str = "dev-secret-change-me"
    token_ttl_seconds: int = 8 * 3600
    admin_email: str = "admin@local"
    admin_password: str = "admin123"

    ticketing_base_url: str = ""
    ticketing_service_token: str = ""

    embedding_provider: str = "hash"  # hash | bge-m3
    rag_top_k: int = 4
    rag_min_sim: float = 0.1


settings = Settings()

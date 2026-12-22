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


settings = Settings()

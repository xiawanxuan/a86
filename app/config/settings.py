from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_NAME: str = "城市隧道盾构施工监测平台"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    TIMESCALE_HOST: str = "localhost"
    TIMESCALE_PORT: int = 5432
    TIMESCALE_USER: str = "postgres"
    TIMESCALE_PASSWORD: str = "postgres"
    TIMESCALE_DATABASE: str = "tunnel_monitor"

    MYSQL_HOST: str = "localhost"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = "root"
    MYSQL_DATABASE: str = "tunnel_ledger"

    HYPERPARAMS_PATH: str = "app/config/hyperparams.yaml"

    BATCH_WRITE_SIZE: int = 5000
    MAX_CONCURRENT_WRITES: int = 8
    SHARD_CHUNK_SIZE: int = 1024 * 1024

    LOG_LEVEL: str = "INFO"
    LOG_DIR: str = "logs"

    CALLBACK_ENABLED: bool = False
    CALLBACK_URL: Optional[str] = None
    CALLBACK_API_KEY: Optional[str] = None
    CALLBACK_AUTH_HEADER: str = "Authorization"
    CALLBACK_AUTH_SCHEME: str = "Bearer"

    @property
    def timescale_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.TIMESCALE_USER}:{self.TIMESCALE_PASSWORD}"
            f"@{self.TIMESCALE_HOST}:{self.TIMESCALE_PORT}/{self.TIMESCALE_DATABASE}"
        )

    @property
    def mysql_url(self) -> str:
        return (
            f"mysql+aiomysql://{self.MYSQL_USER}:{self.MYSQL_PASSWORD}"
            f"@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DATABASE}"
        )


settings = Settings()

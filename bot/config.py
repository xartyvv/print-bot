from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str = Field(..., alias="BOT_TOKEN")
    admin_id: int = Field(..., alias="ADMIN_ID")

    database_url: str = Field(
        "postgresql+asyncpg://printbot:printbot@localhost:5432/printbot",
        alias="DATABASE_URL",
    )
    redis_url: str = Field("redis://localhost:6379/0", alias="REDIS_URL")

    timezone: str = Field("Europe/Moscow", alias="TIMEZONE")
    storage_dir: Path = Field(Path("storage"), alias="STORAGE_DIR")
    payment_timeout_minutes: int = Field(15, alias="PAYMENT_TIMEOUT_MINUTES")
    max_bot_file_mb: int = Field(20, alias="MAX_BOT_FILE_MB")

    default_sbp_bank: str = Field("Укажите банк в настройках", alias="DEFAULT_SBP_BANK")
    default_sbp_phone: str = Field("+79000000000", alias="DEFAULT_SBP_PHONE")
    default_sbp_recipient: str = Field("Получатель", alias="DEFAULT_SBP_RECIPIENT")

    default_price_print_now: int = Field(7, alias="DEFAULT_PRICE_PRINT_NOW")
    default_price_print_deferred: int = Field(5, alias="DEFAULT_PRICE_PRINT_DEFERRED")
    default_price_scan_min: int = Field(25, alias="DEFAULT_PRICE_SCAN_MIN")
    default_price_petition: int = Field(50, alias="DEFAULT_PRICE_PETITION")

    default_help_text: str = Field(
        "Заказы можно забрать по договорённости. По вопросам обращайтесь к администратору.",
        alias="DEFAULT_HELP_TEXT",
    )

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def max_bot_file_bytes(self) -> int:
        return self.max_bot_file_mb * 1024 * 1024

    @property
    def files_dir(self) -> Path:
        return self.storage_dir / "files"

    @property
    def tmp_dir(self) -> Path:
        return self.storage_dir / "tmp"


def load_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]

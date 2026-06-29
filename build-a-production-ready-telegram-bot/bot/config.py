from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR: Final[Path] = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class SubscriptionPlan:
    key: str
    label: str
    price_usd: int
    duration_days: int


PLANS: Final[dict[str, SubscriptionPlan]] = {
    "7d": SubscriptionPlan("7d", "7 Days", 10, 7),
    "30d": SubscriptionPlan("30d", "30 Days", 15, 30),
}


class Settings(BaseSettings):
    telegram_bot_token: str = Field(..., alias="TELEGRAM_BOT_TOKEN")
    btc_wallet_address: str = Field(..., alias="BTC_WALLET_ADDRESS")
    admin_chat_id: int = Field(..., alias="ADMIN_CHAT_ID")
    database_url: str = Field("sqlite+aiosqlite:///./data/bot.db", alias="DATABASE_URL")

    payment_provider: str = Field("blockstream", alias="PAYMENT_PROVIDER")
    blockstream_base_url: str = Field("https://blockstream.info/api", alias="BLOCKSTREAM_BASE_URL")
    btc_usd_rate: float | None = Field(None, alias="BTC_USD_RATE")
    payment_tolerance_percent: float = Field(1.0, alias="PAYMENT_TOLERANCE_PERCENT")

    order_expiration_minutes: int = Field(10, alias="ORDER_EXPIRATION_MINUTES")
    subscription_check_interval_seconds: int = Field(3600, alias="SUBSCRIPTION_CHECK_INTERVAL_SECONDS")
    log_level: str = Field("INFO", alias="LOG_LEVEL")
    protected_content: str = Field("Welcome to the members area. Replace PROTECTED_CONTENT in .env with your private link, group invite, or instructions.", alias="PROTECTED_CONTENT")

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()

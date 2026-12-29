"""بارگذاری تنظیمات از فایل .env / متغیرهای محیطی."""
from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# برای اجرای محلی؛ در کانتینر متغیرها از docker-compose تزریق می‌شوند
load_dotenv(".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # ---- نام سامانه ----
    site_name: str = "enova"

    # ---- PostgreSQL ----
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "noc"
    postgres_user: str = "noc"
    postgres_password: str = "noc"

    # ---- Web ----
    upload_dir: str = "/app/data/uploads"  # مسیر ذخیرهٔ فایل‌های ضمیمهٔ تیکت‌ها
    web_host: str = "0.0.0.0"
    web_port: int = 8000
    secret_key: str = "change-me-secret"
    web_password: str = ""
    admin_username: str = "admin"
    admin_password: str = ""

    # ---- PRTG (اتصال حفظ‌شده برای فرایندهای جدید) ----
    prtg_url: str = ""
    prtg_username: str = ""
    prtg_password: str = ""
    prtg_api_token: str = ""
    prtg_passhash: str = ""
    prtg_verify_ssl: bool = True
    prtg_timeout: float = 15.0
    # بازه، دقت و سقف دادهٔ تاریخی در بررسی پشتیبانی (PRTG: حداکثر ۵ درخواست در دقیقه)
    prtg_history_hours: int = 48
    prtg_history_interval_seconds: int = 1800
    prtg_history_max_sensors: int = 5

    # ---- مدل هوش مصنوعی (سازگار با OpenAI) ----
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_temperature: float = 0.2
    llm_timeout: float = 60.0
    llm_gateway_1_base_url: str = ""
    llm_gateway_1_api_key: str = ""
    llm_gateway_1_model: str = ""

    # ---- تماس تلفنی (Issabel Caller ID) ----
    call_api_key: str = ""  # اگر خالی باشد وب‌سرویس تماس بدون توکن پذیرفته می‌شود
    call_ring_timeout_seconds: int = 300  # مدت نمایش پاپ‌آپ تماس در انتظار پاسخ

    # ---- تلگرام (اطلاع‌رسانی و چت) ----
    telegram_bot_token: str = ""
    telegram_admin_chat_ids: str = ""
    telegram_webhook_secret: str = ""

    @property
    def database_url(self) -> str:
        # اجازه اتصال صریح به یک دیتابیس دیگر (مثلاً Postgres خارجی یا SQLite برای تست)
        override = (os.environ.get("DATABASE_URL") or "").strip()
        if override:
            if override.startswith("postgres://"):
                return "postgresql+psycopg2://" + override[len("postgres://") :]
            if override.startswith("postgresql://"):
                return "postgresql+psycopg2://" + override[len("postgresql://") :]
            return override
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def call_api_key_configured(self) -> bool:
        return bool((self.call_api_key or "").strip())

    # ---- مشتقات اتصال مدل ----
    @property
    def ai_base_url(self) -> str:
        return (self.llm_gateway_1_base_url or self.llm_base_url or "").strip()

    @property
    def ai_model(self) -> str:
        return (self.llm_gateway_1_model or self.llm_model or "").strip()

    @property
    def ai_api_key(self) -> str:
        return (self.llm_gateway_1_api_key or self.llm_api_key or "").strip()

    @property
    def ai_enabled(self) -> bool:
        return bool(self.ai_base_url and self.ai_model)

    # ---- مشتقات تلگرام ----
    @property
    def telegram_chat_ids(self) -> list[str]:
        raw = (self.telegram_admin_chat_ids or "").replace(";", ",")
        return [part.strip() for part in raw.split(",") if part.strip()]

    @property
    def telegram_enabled(self) -> bool:
        return bool((self.telegram_bot_token or "").strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

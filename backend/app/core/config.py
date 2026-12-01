from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Все секреты и настройки окружения читаются только из переменных окружения / .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"  # dev | test | prod
    database_url: str = "postgresql+asyncpg://hr:hr@localhost:5432/hr"
    redis_url: str = "redis://localhost:6379/0"

    # Подпись сессионных JWT
    secret_key: str = Field(min_length=32)
    session_ttl_hours: int = 12
    cookie_secure: bool = False

    # Шифрование ПДн: base64 32-байтные ключи. Формат: "v1:<key>,v2:<key>" — первый ключ активный.
    phone_enc_keys: str
    # Ключ HMAC для поиска/дедупликации по телефону (не меняется без перехеширования)
    phone_hash_key: str

    timezone: str = "Asia/Almaty"
    cors_origins: str = "http://localhost:5173"

    data_retention_days: int = 365

    # ---- WhatsApp Business Cloud API ----
    # Базовый URL Graph API. В песочнице указывает на wa-mock (http://wa-mock:9000)
    wa_api_base: str = "https://graph.facebook.com"
    wa_api_version: str = "v23.0"
    wa_phone_number_id: str = ""
    wa_business_account_id: str = ""  # WABA ID — для синхронизации шаблонов
    wa_access_token: str = ""
    wa_app_secret: str = ""  # для проверки подписи webhook (X-Hub-Signature-256)
    wa_verify_token: str = ""  # для подтверждения webhook в кабинете Meta
    wa_display_phone: str = ""  # номер отправителя — только для отображения

    # ---- ИИ-ассистент (включается флагом ai в «Настройках») ----
    anthropic_api_key: str = ""  # ключ Claude API; пусто — ИИ недоступен
    ai_model: str = "claude-opus-5-5"
    ai_effort: str = "low"  # короткие ответы в чате: low достаточно и дешевле
    ai_timeout_seconds: float = 20.0

    # Выполнять фоновые задачи прямо в запросе (тесты/отладка), без воркера
    tasks_inline: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]

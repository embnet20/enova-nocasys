"""تلگرام — اطلاع‌رسانی به کارشناسان و چت با مدل هوش مصنوعی."""
from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Any

import httpx

from ..config import settings

log = logging.getLogger("support.telegram")


class TelegramError(RuntimeError):
    """خطای ارسال یا دریافت از تلگرام."""


class TelegramClient:
    def __init__(self) -> None:
        self.token = (settings.telegram_bot_token or "").strip()
        self.timeout = 20.0

    @property
    def configured(self) -> bool:
        return bool(self.token)

    @property
    def chat_ids(self) -> list[str]:
        return settings.telegram_chat_ids

    def webhook_secret(self) -> str:
        """کلید مسیر وب‌هوک؛ از تنظیمات یا مشتق از SECRET_KEY."""
        explicit = (settings.telegram_webhook_secret or "").strip()
        if explicit:
            return explicit
        return hmac.new(
            (settings.secret_key or "change-me-secret").encode(),
            b"telegram-webhook",
            hashlib.sha256,
        ).hexdigest()[:32]

    def verify_webhook_secret(self, value: str) -> bool:
        return hmac.compare_digest(self.webhook_secret(), (value or "").strip())

    def _url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.token}/{method}"

    async def _call(self, method: str, payload: dict[str, Any]) -> dict:
        if not self.token:
            raise TelegramError("توکن ربات تلگرام تنظیم نشده است")
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(self._url(method), json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as exc:
            raise TelegramError(f"تلگرام پاسخ {exc.response.status_code} داد") from exc
        except httpx.HTTPError as exc:
            raise TelegramError(f"خطا در اتصال به تلگرام: {exc}") from exc
        except ValueError as exc:
            raise TelegramError("پاسخ تلگرام JSON معتبر نبود") from exc
        if not data.get("ok"):
            raise TelegramError(str(data.get("description") or "پاسخ ناموفق تلگرام"))
        return data

    async def send_message(self, text: str, chat_id: str | int | None = None) -> list[dict]:
        """ارسال پیام؛ اگر chat_id داده نشود به همهٔ کارشناسان اطلاع می‌دهد."""
        targets = [str(chat_id)] if chat_id is not None else self.chat_ids
        if not targets:
            raise TelegramError("هیچ شناسهٔ چتی برای اطلاع‌رسانی تنظیم نشده است")
        results: list[dict] = []
        for target in targets:
            results.append(
                await self._call(
                    "sendMessage",
                    {"chat_id": target, "text": text, "disable_web_page_preview": True},
                )
            )
        return results

    async def notify(self, text: str) -> bool:
        """اطلاع‌رسانی بی‌صدا؛ نبود تنظیمات یا خطا باعث خرابی فرایند نمی‌شود."""
        if not self.configured or not self.chat_ids:
            return False
        try:
            await self.send_message(text)
            return True
        except TelegramError as exc:
            log.warning("telegram notify failed: %s", exc)
            return False

    async def handle_update(self, update: dict) -> str | None:
        """پردازش پیام دریافتی: پاسخ با مدل هوش مصنوعی به همان چت."""
        message = update.get("message") or update.get("edited_message") or {}
        text = (message.get("text") or "").strip()
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        if not text or chat_id is None:
            return None

        from ..core.assistant import reply_to_telegram  # جلوگیری از import چرخه‌ای

        answer = await reply_to_telegram(text)
        await self.send_message(answer, chat_id=chat_id)
        return answer

    async def test(self) -> dict:
        if not self.configured:
            return {"ok": False, "message": "توکن ربات تلگرام تنظیم نشده است"}
        try:
            data = await self._call("getMe", {})
        except TelegramError as exc:
            return {"ok": False, "message": str(exc)}
        username = (data.get("result") or {}).get("username") or "بدون نام"
        if not self.chat_ids:
            return {
                "ok": True,
                "message": f"ربات @{username} در دسترس است؛ اما هیچ chat_id برای اطلاع‌رسانی تنظیم نشده",
            }
        return {"ok": True, "message": f"ربات @{username} در دسترس است ({len(self.chat_ids)} مقصد اطلاع‌رسانی)"}


telegram = TelegramClient()

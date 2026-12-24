"""وب‌هوک‌های بیرونی — دریافت پیام تلگرام و پاسخ با مدل."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..integrations.telegram import TelegramError, telegram

log = logging.getLogger("support.webhooks")

router = APIRouter()


@router.post("/api/telegram/webhook/{secret}")
async def telegram_webhook(secret: str, request: Request):
    if not telegram.verify_webhook_secret(secret):
        raise HTTPException(status_code=403, detail="forbidden")
    try:
        update = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid json") from None
    try:
        answer = await telegram.handle_update(update)
    except TelegramError as exc:
        log.warning("telegram chat failed: %s", exc)
        return {"ok": True, "replied": False, "error": str(exc)}
    return {"ok": True, "replied": bool(answer)}

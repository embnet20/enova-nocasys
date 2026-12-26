"""اتصال‌های بیرونی سامانه: PRTG، مدل هوش مصنوعی و تلگرام.

این ماژول‌ها فقط «اتصال» را نگه می‌دارند تا فرایندهای جدید پشتیبانی روی آن‌ها
ساخته شوند.
"""
from .ai import AIClient, AIError, ai
from .prtg import PRTGClient, PRTGError, PRTGRateLimitError, prtg
from .telegram import TelegramClient, TelegramError, telegram

__all__ = [
    "AIClient",
    "AIError",
    "PRTGClient",
    "PRTGError",
    "PRTGRateLimitError",
    "TelegramClient",
    "TelegramError",
    "ai",
    "prtg",
    "telegram",
]

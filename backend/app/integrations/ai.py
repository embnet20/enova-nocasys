"""کلاینت مدل هوش مصنوعی — سازگار با API نوع OpenAI."""
from __future__ import annotations

from typing import Any

import httpx

from ..config import settings


class AIError(RuntimeError):
    """خطای فراخوانی مدل."""


class AIClient:
    def __init__(self) -> None:
        self.base_url = (settings.ai_base_url or "").strip()
        self.model = (settings.ai_model or "").strip()
        self.api_key = (settings.ai_api_key or "").strip()
        self.temperature = float(settings.llm_temperature or 0.2)
        self.timeout = float(settings.llm_timeout or 60)

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)

    @property
    def endpoint(self) -> str:
        base = self.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        if base.endswith("/v1"):
            return f"{base}/chat/completions"
        return f"{base}/v1/chat/completions"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def chat(
        self,
        messages: list[dict[str, str]],
        system: str = "",
        temperature: float | None = None,
    ) -> str:
        if not self.configured:
            raise AIError("مدل هوش مصنوعی پیکربندی نشده است (BASE_URL و MODEL)")
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": ([{"role": "system", "content": system}] if system else []) + messages,
            "temperature": self.temperature if temperature is None else temperature,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    self.endpoint, json=payload, headers=self._headers()
                )
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as exc:
            raise AIError(f"مدل پاسخ {exc.response.status_code} داد") from exc
        except httpx.HTTPError as exc:
            raise AIError(f"خطا در اتصال به مدل: {exc}") from exc
        except ValueError as exc:
            raise AIError("پاسخ مدل JSON معتبر نبود") from exc

        try:
            return str(data["choices"][0]["message"]["content"]).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise AIError("ساختار پاسخ مدل نامعتبر است") from exc

    async def test(self) -> dict:
        if not self.configured:
            return {"ok": False, "message": "مدل پیکربندی نشده است (BASE_URL/MODEL)"}
        try:
            answer = await self.chat(
                [{"role": "user", "content": "فقط بنویس: اتصال برقرار است"}],
                temperature=0,
            )
        except AIError as exc:
            return {"ok": False, "message": str(exc)}
        preview = answer[:80] + ("…" if len(answer) > 80 else "")
        return {"ok": True, "message": f"مدل «{self.model}» پاسخ داد: {preview}"}


ai = AIClient()

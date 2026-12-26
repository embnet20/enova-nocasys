"""کلاینت PRTG — خواندن سنسورها، کانال‌ها، دادهٔ تاریخی و بررسی سلامت اتصال."""
from __future__ import annotations

import datetime as dt
import re
import time
from typing import Any

import httpx

from ..config import settings

# محدودیت مستند PRTG برای دادهٔ تاریخی: حداکثر ۵ درخواست در دقیقه
HISTORY_CALL_LIMIT = 5
HISTORY_CALL_WINDOW = 60.0
_history_call_times: list[float] = []


class PRTGError(RuntimeError):
    """خطای اتصال یا پاسخ PRTG."""


class PRTGRateLimitError(PRTGError):
    """رسیدن به محدودیت نرخ درخواست دادهٔ تاریخی PRTG."""


def _has_ip(value: Any, ip: str) -> bool:
    """تطبیق کامل IP تا IPهای مشابه (مثل ۱۰.۰.۰.۱ و ۱۰.۰.۰.۱۰) اشتباه نشوند."""
    if value is None or value == "":
        return False
    pattern = r"(?<![0-9A-Za-z.])" + re.escape(ip) + r"(?![0-9A-Za-z.])"
    return re.search(pattern, str(value)) is not None


def _row_has_ip(row: dict, ip: str) -> bool:
    """IP فقط در فیلدهای شناسایی دستگاه/سنسور جست‌وجو می‌شود، نه در پیام یا مقدار."""
    return any(
        _has_ip(row.get(field), ip)
        for field in ("host", "device", "sensor", "name")
    )


class PRTGClient:
    def __init__(self) -> None:
        self.base_url = (settings.prtg_url or "").strip().rstrip("/")
        if self.base_url.endswith("/api"):
            self.base_url = self.base_url[: -len("/api")]
        self.username = (settings.prtg_username or "").strip()
        self.password = settings.prtg_password or ""
        self.api_token = (settings.prtg_api_token or "").strip()
        self.passhash = (settings.prtg_passhash or "").strip()
        self.verify_ssl = bool(settings.prtg_verify_ssl)
        self.timeout = float(settings.prtg_timeout or 15)

    @property
    def configured(self) -> bool:
        if not self.base_url:
            return False
        return bool(self.api_token or self.passhash or self.username)

    @property
    def auth_label(self) -> str:
        if self.api_token:
            return "API Token"
        if self.passhash:
            return "Passhash"
        if self.username:
            return "نام کاربری/رمز"
        return "پیکربندی نشده"

    def _auth_params(self) -> dict[str, str]:
        if self.api_token:
            return {"apitoken": self.api_token}
        if self.passhash and self.username:
            return {"username": self.username, "passhash": self.passhash}
        if self.username:
            return {"username": self.username, "password": self.password}
        return {}

    async def _get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict:
        if not self.configured:
            raise PRTGError("اتصال PRTG پیکربندی نشده است (PRTG_URL و توکن/کاربر)")
        merged: dict[str, Any] = {"output": "json"}
        merged.update(self._auth_params())
        if params:
            merged.update(params)
        url = f"{self.base_url}/api/{path.lstrip('/')}"
        request_timeout = self.timeout if timeout is None else timeout
        try:
            async with httpx.AsyncClient(
                verify=self.verify_ssl,
                timeout=request_timeout,
                follow_redirects=True,
            ) as client:
                response = await client.get(url, params=merged)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as exc:
            raise PRTGError(
                f"PRTG پاسخ {exc.response.status_code} داد"
            ) from exc
        except httpx.HTTPError as exc:
            raise PRTGError(f"خطا در اتصال به PRTG: {exc}") from exc
        except ValueError as exc:
            raise PRTGError("پاسخ PRTG JSON معتبر نبود") from exc
        if not isinstance(data, dict):
            raise PRTGError("ساختار پاسخ PRTG نامعتبر است")
        return data

    async def sensors(self, count: int = 100) -> list[dict]:
        data = await self._get(
            "table.json",
            {"content": "sensors", "count": count, "columns": "objid,sensor,device,status,lastvalue"},
        )
        rows = data.get("sensors") or []
        return [row for row in rows if isinstance(row, dict)]

    async def sensors_for_ip(self, ip: str, count: int = 100) -> list[dict]:
        """سنسورهای دستگاه‌هایی که IP ثبت‌شده در host، نام دستگاه یا نام سنسور آمده است."""
        ip = (ip or "").strip()
        if not ip:
            return []
        columns = "objid,sensor,device,host,status,lastvalue,message,priority,type,tags"
        data = await self._get(
            "table.json",
            {
                "content": "sensors",
                "count": count,
                "columns": columns,
                "filter": f"host=@sub({ip})",
            },
        )
        rows = [
            row
            for row in (data.get("sensors") or [])
            if isinstance(row, dict) and _row_has_ip(row, ip)
        ]
        if rows:
            return rows
        data = await self._get(
            "table.json", {"content": "sensors", "count": 500, "columns": columns}
        )
        all_rows = [row for row in (data.get("sensors") or []) if isinstance(row, dict)]
        return [row for row in all_rows if _row_has_ip(row, ip)]

    async def channels(self, sensor_id: str | int) -> list[dict]:
        """کانال‌های یک سنسور همراه با آخرین مقدار نمایشی."""
        data = await self._get(
            "table.json",
            {
                "content": "channels",
                "id": sensor_id,
                "columns": "name,lastvalue",
            },
        )
        rows = data.get("channels") or []
        return [row for row in rows if isinstance(row, dict)]

    async def historic(
        self,
        sensor_id: str | int,
        start: dt.datetime,
        end: dt.datetime,
        avg: int = 1800,
    ) -> list[dict]:
        """دادهٔ تاریخی یک سنسور در بازهٔ مشخص با میانگین‌گیری هر avg ثانیه.

        PRTG برای این API حداکثر ۵ درخواست در دقیقه می‌پذیرد؛ درخواست بیش از حد
        با خطای محدودیت نرخ رد می‌شود تا صف طولانی و تایم‌اوت ایجاد نشود.
        """
        now = time.monotonic()
        while _history_call_times and now - _history_call_times[0] >= HISTORY_CALL_WINDOW:
            _history_call_times.pop(0)
        if len(_history_call_times) >= HISTORY_CALL_LIMIT:
            raise PRTGRateLimitError(
                "محدودیت PRTG برای دادهٔ تاریخی (حداکثر ۵ درخواست در دقیقه)؛ "
                "چند لحظه بعد دوباره بررسی کنید"
            )
        _history_call_times.append(now)
        data = await self._get(
            "historicdata.json",
            {
                "id": sensor_id,
                "avg": max(60, int(avg or 60)),
                "sdate": start.strftime("%Y-%m-%d-%H-%M-%S"),
                "edate": end.strftime("%Y-%m-%d-%H-%M-%S"),
                "usecaption": 1,
            },
            timeout=max(self.timeout, 30.0),
        )
        rows = data.get("histdata") or []
        return [row for row in rows if isinstance(row, dict)]

    async def sensor(self, sensor_id: int) -> dict | None:
        data = await self._get(f"table.json", {"content": "sensors", "id": sensor_id, "count": 1})
        rows = data.get("sensors") or []
        for row in rows:
            if str(row.get("objid")) == str(sensor_id):
                return row
        return rows[0] if rows else None

    async def test(self) -> dict:
        if not self.configured:
            return {"ok": False, "message": "PRTG پیکربندی نشده است (PRTG_URL خالی یا بدون اعتبارنامه)"}
        try:
            data = await self._get("table.json", {"content": "sensors", "count": 1})
        except PRTGError as exc:
            return {"ok": False, "message": str(exc)}
        version = data.get("prtg-version") or "نامشخص"
        return {"ok": True, "message": f"اتصال PRTG برقرار است (نسخهٔ {version})"}


prtg = PRTGClient()

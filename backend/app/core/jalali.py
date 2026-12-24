"""تبدیل تاریخ میلادی به شمسی (جلالی) و قالب‌بندی نمایش آن در قالب‌ها."""
from __future__ import annotations

import datetime as dt
import re

IRAN_TZ = dt.timezone(dt.timedelta(hours=3, minutes=30), "Asia/Tehran")

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_JALALI_RE = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$")


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        365 * gy
        + (gy2 + 3) // 4
        - (gy2 + 99) // 100
        + (gy2 + 399) // 400
        - 80
        + gd
        + g_d_m[gm - 1]
    )
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    jy += 1595
    days = (
        -355668
        + 365 * jy
        + (jy // 33) * 8
        + ((jy % 33) + 3) // 4
        + jd
        + ((jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186)
    )
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0
    sal_a = [0, 31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31, 0]
    gm = 0
    while gm < 13 and gd > sal_a[gm]:
        gd -= sal_a[gm]
        gm += 1
    return gy, gm, gd


def _to_iran(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(IRAN_TZ)


def format_jalali(value, with_time: bool = False) -> str:
    """تاریخ/زمان را شمسی برمی‌گرداند؛ برای مقدار خالی «—» می‌دهد."""
    if not value:
        return "—"
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    if isinstance(value, dt.datetime):
        local = _to_iran(value)
        jy, jm, jd = gregorian_to_jalali(local.year, local.month, local.day)
        text = f"{jy:04d}/{jm:02d}/{jd:02d}"
        if with_time:
            text += f" {local.hour:02d}:{local.minute:02d}"
        return text
    if isinstance(value, dt.date):
        jy, jm, jd = gregorian_to_jalali(value.year, value.month, value.day)
        return f"{jy:04d}/{jm:02d}/{jd:02d}"
    return str(value)


def normalize_date_input(value) -> str:
    """ورودی تاریخ شمسی را یکدست می‌کند (ارقام لاتین، جداکننده /، صفر ابتدایی)."""
    text = str(value or "").translate(_DIGITS).strip()
    if not text:
        return ""
    text = re.sub(r"[-.]", "/", text)
    match = _JALALI_RE.match(text)
    if match:
        jy, jm, jd = (int(part) for part in match.groups())
        if 1 <= jm <= 12 and 1 <= jd <= 31:
            return f"{jy:04d}/{jm:02d}/{jd:02d}"
    return text

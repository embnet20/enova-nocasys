"""فرایند پشتیبانی مبتنی بر سرویس.

برای یک سرویس ثبت‌شده درخواست پشتیبانی باز می‌شود و سامانه فقط سنسورهای مرتبط
(پینگ و باند) را روی IPهای همان سرویس (Station، رادیو AP، IPهای استاتیک سرویس و
IPهای اختصاص‌یافته به همان سرویس در مدیریت IP) از PRTG می‌خواند.
اگر دادهٔ مانیتورینگی پیدا نشود، سامانه تشخیص می‌دهد و تحلیل خودکار انجام نمی‌دهد.
وضعیت دو روز گذشتهٔ هر سنسور (نوسان و افت بسته و قطعی پینگ، کمینه/میانگین/بیشینهٔ
باند در بازه‌های مختلف) تحلیل می‌شود، مدل هوش مصنوعی وضعیت را فقط با توجه به تاریخچهٔ
مشکلات و اقدامات همین سرویس بررسی می‌کند و نتیجه همان لحظه در دیتابیس ذخیره می‌شود.
نتیجهٔ نهایی، اقدامات انجام‌شده و فرد انجام‌دهنده نیز پس از بررسی توسط کارشناس ثبت و
برای پشتیبانی‌های بعدی همین سرویس نگه داشته می‌شود.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import math

from sqlalchemy.orm import Session

from ..config import settings
from ..integrations.ai import AIError, ai
from ..integrations.prtg import PRTGRateLimitError, PRTGError, prtg
from ..models import (
    TICKET_STATUS_LABELS,
    Employee,
    IPAssignment,
    Service,
    SupportCheck,
    SupportTicket,
    utcnow,
)
from .ip_manager import role_label_map
from .jalali import IRAN_TZ, format_jalali

PRTG_STATUS_LABELS = {
    "1": "Unknown (ناشناخته)",
    "2": "Collecting (در حال جمع‌آوری)",
    "3": "Up (سالم)",
    "4": "Warning (هشدار)",
    "5": "Down (قطع)",
    "6": "No Probe (بدون پروب)",
    "7": "Paused (متوقف)",
}

CATEGORY_LABELS = {
    "ping": "پینگ",
    "bandwidth": "باند",
}

PERSIAN_HOURS = {6: "۶", 12: "۱۲", 24: "۲۴", 48: "۴۸"}

SYSTEM_PROMPT = (
    "تو کارشناس ارشد پشتیبانی شبکهٔ رادیویی و مانیتورینگ PRTG هستی. "
    "فقط بر پایهٔ دادهٔ مانیتورینگ، اطلاعات سرویس و تاریخچهٔ پشتیبانی که به تو داده "
    "می‌شود تحلیل کن و چیزی از خودت نساز. قواعد مهم تحلیل: "
    "۱) ابتدا علت را از سلسله‌مراتب شبکه استنباط کن؛ اگر رادیو مشتری (Station) و "
    "رادیو AP هر دو Down باشند، علت را قطعی پاپ سایت یا لینک بالادست اعلام کن، نه "
    "قطعی آنتن/رادیوی AP؛ چون با قطع پاپ سایت، AP هم قطع نمایش داده می‌شود. "
    "۲) اگر فقط رادیو مشتری قطع و AP سالم باشد، مشکل را سمت مشتری (آنتن، رادیو، برق "
    "یا تنظیمات) بدان. ۳) اگر AP قطع و رادیو مشتری سالم باشد، احتمال مشکل خود AP، "
    "پورت یا برق آن را مطرح کن. ۴) اگر برای IPها سنسوری پیدا نشده، آن را کمبود داده و "
    "نیاز به بررسی ثبت IPها اعلام کن و تشخیص قطعی نده. "
    "۵) دادهٔ تاریخی بازهٔ تحلیل‌شده (نوسان پینگ، افت بسته، بازه‌های قطع/بدون پاسخ و "
    "کمینه/میانگین/بیشینهٔ باند در بازه‌های مختلف) را در تشخیص بیاور؛ مثلاً افت بسته "
    "یا قطعی‌های موقت در گذشته حتی اگر وضعیت فعلی سالم است نشانهٔ ناپایداری لینک، "
    "تداخل رادیویی یا مشکل برق است. "
    "۶) تاریخچهٔ پشتیبانی که داده می‌شود فقط مربوط به همین سرویس است. تشخیص و "
    "پیشنهاد اقدام را حتماً بر پایهٔ تاریخچهٔ مشکلات و اقدامات همین سرویس (موضوع مشکل، "
    "نتیجه، اقدامات انجام‌شده و فرد انجام‌دهنده) بنا کن؛ اگر مشکل مشابهی قبلاً حل شده، "
    "همان اقدام را با ارجاع به سابقه پیشنهاد بده. اگر تاریخچه خالی است صریح بگو سابقه‌ای "
    "ثبت نشده و از سرویس‌های دیگر همان مشتری یا حدس‌های بی‌پایه استفاده نکن. "
    "پاسخ را فارسی، ساختار‌یافته و کوتاه با این بخش‌ها بده: «وضعیت فعلی»، «علت احتمالی»، "
    "«پیشنهاد اقدام»، «اولویت». در پایان یک جملهٔ کوتاه مناسب اطلاع‌رسانی به مشتری بنویس."
)


# ---------------------------------------------------------------------------
# اهداف بررسی (IPهای ثبت‌شده برای دستگاه‌های مشتری)
# ---------------------------------------------------------------------------
def service_targets(db: Session, service: Service) -> list[dict]:
    """IPهای ثبت‌شده برای دستگاه‌های مشتری: Station، AP، استاتیک و مدیریت IP."""
    targets: list[dict] = []
    seen: set[str] = set()

    def add(role: str, label: str, ip: str, source: str = "سرویس") -> None:
        ip = (ip or "").strip()
        if not ip or ip in seen:
            return
        seen.add(ip)
        targets.append({"role": role, "label": label, "ip": ip, "source": source})

    add("station", "رادیو مشتری (Station)", service.station_ip)
    add("ap", "رادیو AP", service.ap_ip)
    for row in service.static_ips:
        add("static", "IP استاتیک سرویس", row.ip, "IP استاتیک")

    labels = role_label_map(db)
    # فقط IPهایی که به همین سرویس اختصاص یافته‌اند؛ IPهای سرویس‌های دیگر مشتری
    # نباید در بررسی و اقدامات این سرویس نقش داشته باشند.
    assignments = (
        db.query(IPAssignment)
        .filter(IPAssignment.service_id == service.id)
        .order_by(IPAssignment.id)
        .all()
    )
    for item in assignments:
        label = labels.get(item.role or "", "") or "دستگاه مشتری"
        add("device", label, item.ip, "مدیریت IP")
    return targets


def _status_label(value) -> str:
    code = str(value if value is not None else "").strip()
    if not code:
        return "نامشخص"
    return PRTG_STATUS_LABELS.get(code, f"نامشخص ({code})")


def _sensor_category(row: dict) -> str:
    """نوع سنسور: ping یا bandwidth؛ بقیهٔ سنسورها (CPU، دیسک و ...) نادیده گرفته می‌شوند."""
    text = " ".join(
        str(row.get(key, "") or "") for key in ("type", "tags", "sensor", "name")
    ).lower()
    if "ping" in text:
        return "ping"
    if any(
        token in text
        for token in (
            "traffic",
            "bandwidth",
            "sflow",
            "netflow",
            "ipfix",
            "ترافیک",
            "باند",
        )
    ):
        return "bandwidth"
    return ""


def _normalize_sensor(row: dict) -> dict:
    code = str(row.get("status", row.get("status_raw", "")) or "").strip()
    category = _sensor_category(row)
    return {
        "id": str(row.get("objid", "") or ""),
        "name": str(row.get("sensor", row.get("name", "")) or ""),
        "device": str(row.get("device", "") or ""),
        "host": str(row.get("host", "") or ""),
        "type": str(row.get("type", "") or ""),
        "tags": str(row.get("tags", "") or ""),
        "category": category,
        "category_label": CATEGORY_LABELS.get(category, ""),
        "status_code": code,
        "status": _status_label(code),
        "lastvalue": str(row.get("lastvalue", "") or ""),
        "message": str(row.get("message", "") or ""),
        "history": {},
    }


# ---------------------------------------------------------------------------
# تحلیل دادهٔ تاریخی (پینگ و باند)
# ---------------------------------------------------------------------------
def _to_float(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    text = (
        str(value)
        .strip()
        .replace("%", "")
        .replace(",", "")
        .replace("٬", "")
        .replace(" ", "")
    )
    if not text or text in ("-", "—"):
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _coverage_pct(row: dict) -> float | None:
    value = _to_float(row.get("coverage"))
    if value is not None:
        return max(0.0, min(100.0, value))
    raw = _to_float(row.get("coverage_raw"))
    if raw is not None:
        return max(0.0, min(100.0, raw / 100.0))
    return None


def _channel_keys(rows: list[dict]) -> list[str]:
    ignored = {"datetime", "datetime_raw", "coverage", "coverage_raw", "downtime"}
    keys: list[str] = []
    for row in rows:
        for key in row.keys():
            low = str(key).strip().lower()
            if low in ignored or low.endswith("_raw") or low.endswith("(raw)"):
                continue
            if key not in keys:
                keys.append(key)
    return keys


def _format_rate(kbps: float | None) -> str:
    """تبدیل سرعت (kbit/s) به متن خوانا."""
    if kbps is None:
        return ""
    if kbps >= 1000:
        return f"{kbps / 1000:.2f} Mbit/s"
    if kbps >= 1:
        return f"{kbps:.1f} kbit/s"
    return f"{kbps * 1000:.0f} bit/s"


def _analyze_ping_history(
    rows: list[dict], slot_minutes: float, hours: int
) -> dict:
    keys = _channel_keys(rows)
    time_key = next(
        (
            key
            for key in keys
            if "ping time" in key.lower() or "response time" in key.lower()
        ),
        "",
    )
    if not time_key:
        time_key = next(
            (
                key
                for key in keys
                if "ping" in key.lower()
                and ("time" in key.lower() or "ms" in key.lower())
            ),
            "",
        )
    if not time_key:
        return {"available": False, "error": "کانال زمان پینگ در این سنسور پیدا نشد."}
    loss_key = next(
        (
            key
            for key in keys
            if "packet loss" in key.lower() or key.lower() == "loss"
        ),
        "",
    )
    min_key = next(
        (
            key
            for key in keys
            if key.lower()
            in ("minimum", "min response time", "minimum response time")
        ),
        "",
    )
    max_key = next(
        (
            key
            for key in keys
            if key.lower()
            in ("maximum", "max response time", "maximum response time")
        ),
        "",
    )

    values = [_to_float(row.get(time_key)) for row in rows]
    coverages = [_coverage_pct(row) for row in rows]
    losses = [_to_float(row.get(loss_key)) if loss_key else None for row in rows]
    valid = [value for value in values if value is not None]
    loss_values = [value for value in losses if value is not None]
    if not valid and not loss_values:
        return {"available": False, "error": "دادهٔ تاریخی پینگ در این بازه ثبت نشده است."}

    avg_ms = sum(valid) / len(valid) if valid else None
    min_ms = min(valid) if valid else None
    max_ms = max(valid) if valid else None
    diffs = [abs(valid[i] - valid[i - 1]) for i in range(1, len(valid))]
    jitter = sum(diffs) / len(diffs) if diffs else None

    intra_pairs: list[float] = []
    if min_key and max_key:
        for row in rows:
            low = _to_float(row.get(min_key))
            high = _to_float(row.get(max_key))
            if low is not None and high is not None and high >= low:
                intra_pairs.append(high - low)
    intra_jitter = sum(intra_pairs) / len(intra_pairs) if intra_pairs else None

    slots = len(rows)
    timeout_slots = 0
    covered_slots = 0.0
    for value, coverage, loss in zip(values, coverages, losses):
        coverage_eff = (
            coverage
            if coverage is not None
            else (100.0 if value is not None else 0.0)
        )
        if (
            coverage_eff <= 0
            or value is None
            or (loss is not None and loss >= 99.9)
        ):
            timeout_slots += 1
        covered_slots += coverage_eff / 100.0
    total_minutes = slots * slot_minutes
    covered_minutes = covered_slots * slot_minutes
    availability = (100.0 * covered_slots / slots) if slots else 0.0

    return {
        "available": True,
        "category": "ping",
        "hours": hours,
        "slot_minutes": slot_minutes,
        "slots": slots,
        "samples": len(valid),
        "channel": time_key,
        "avg_ms": round(avg_ms, 2) if avg_ms is not None else None,
        "min_ms": round(min_ms, 2) if min_ms is not None else None,
        "max_ms": round(max_ms, 2) if max_ms is not None else None,
        "jitter_ms": round(jitter, 2) if jitter is not None else None,
        "intra_jitter_ms": round(intra_jitter, 2) if intra_jitter is not None else None,
        "loss_avg_pct": round(sum(loss_values) / len(loss_values), 2)
        if loss_values
        else None,
        "loss_max_pct": round(max(loss_values), 2) if loss_values else None,
        "loss_slots": sum(1 for value in loss_values if value > 0),
        "timeout_slots": timeout_slots,
        "availability_pct": round(availability, 1),
        "downtime_minutes": int(round(max(0.0, total_minutes - covered_minutes))),
        "series_ms": [
            round(value, 2) if value is not None else None for value in values
        ],
        "series_max_ms": round(max(valid), 2) if valid else 0,
    }


def _analyze_bandwidth_history(
    rows: list[dict], slot_minutes: float, hours: int
) -> dict:
    keys = _channel_keys(rows)
    speed_keys = [
        key
        for key in keys
        if "speed" in key.lower() and "volume" not in key.lower()
    ]
    if not speed_keys:
        speed_keys = [
            key
            for key in keys
            if any(
                token in key.lower()
                for token in ("traffic", "bandwidth", "bit/s", "mbps", "kbps")
            )
            and "volume" not in key.lower()
            and "packet loss" not in key.lower()
        ]
    if not speed_keys:
        return {"available": False, "error": "کانال سرعت باند در این سنسور پیدا نشد."}

    def order(key: str) -> tuple[int, str]:
        low = key.lower()
        if "total" in low:
            rank = 0
        elif " in" in low:
            rank = 1
        elif "out" in low:
            rank = 2
        else:
            rank = 3
        return rank, key

    speed_keys = sorted(speed_keys, key=order)[:3]
    window_hours = [value for value in (6, 12, 24, 48) if value <= max(1, hours)]
    if hours not in window_hours:
        window_hours.append(max(1, hours))

    channels: list[dict] = []
    for key in speed_keys:
        series: list[float | None] = []
        for row in rows:
            raw = _to_float(row.get(key))
            # مقدار خام سرعت در PRTG بایت بر ثانیه است → kbit/s
            series.append(
                round(raw * 8.0 / 1000.0, 3) if raw is not None else None
            )
        valid = [value for value in series if value is not None]
        if not valid:
            continue
        windows: list[dict] = []
        for span_hours in window_hours:
            need = max(1, int(round(span_hours * 60 / slot_minutes)))
            vals = [value for value in series[-need:] if value is not None]
            label = f"{PERSIAN_HOURS.get(span_hours, span_hours)} ساعت آخر"
            if not vals:
                windows.append(
                    {
                        "hours": span_hours,
                        "label": label,
                        "samples": 0,
                        "min_text": "",
                        "avg_text": "",
                        "max_text": "",
                    }
                )
                continue
            avg_val = sum(vals) / len(vals)
            windows.append(
                {
                    "hours": span_hours,
                    "label": label,
                    "samples": len(vals),
                    "min_text": _format_rate(min(vals)),
                    "avg_text": _format_rate(avg_val),
                    "max_text": _format_rate(max(vals)),
                }
            )
        avg_all = sum(valid) / len(valid)
        channels.append(
            {
                "name": key,
                "series_kbps": series,
                "series_max_kbps": round(max(valid), 3),
                "windows": windows,
                "min_text": _format_rate(min(valid)),
                "avg_text": _format_rate(avg_all),
                "max_text": _format_rate(max(valid)),
            }
        )
    if not channels:
        return {"available": False, "error": "دادهٔ تاریخی باند در این بازه ثبت نشده است."}
    return {
        "available": True,
        "category": "bandwidth",
        "hours": hours,
        "slot_minutes": slot_minutes,
        "slots": len(rows),
        "channels": channels,
    }


def analyze_history(
    category: str, rows: list[dict], slot_minutes: float, hours: int
) -> dict:
    if not rows:
        return {"available": False, "error": "دادهٔ تاریخی در بازهٔ مدنظر ثبت نشده است."}
    if category == "ping":
        return _analyze_ping_history(rows, slot_minutes, hours)
    if category == "bandwidth":
        return _analyze_bandwidth_history(rows, slot_minutes, hours)
    return {"available": False, "error": "این نوع سنسور تحلیل تاریخی ندارد."}


def _history_window(hours: int) -> tuple[dt.datetime, dt.datetime]:
    """بازهٔ درخواست تاریخچه به وقت محلی ایران (هم‌زمان با ساعت سرور PRTG)."""
    now_local = dt.datetime.now(IRAN_TZ).replace(tzinfo=None, second=0, microsecond=0)
    return now_local - dt.timedelta(hours=hours), now_local


async def collect_snapshot(db: Session, service: Service) -> dict:
    """خواندن وضعیت و تاریخچهٔ دو روز گذشتهٔ سنسورهای پینگ/باند IPهای مشتری."""
    hours = max(1, int(settings.prtg_history_hours or 48))
    interval = max(60, int(settings.prtg_history_interval_seconds or 1800))
    slot_minutes = interval / 60.0
    history_budget = max(0, int(settings.prtg_history_max_sensors or 0))
    slots = max(1, int(round(hours * 3600 / interval)))

    snapshot: dict = {
        "fetched_at": utcnow().isoformat(timespec="seconds"),
        "prtg_configured": prtg.configured,
        "history_hours": hours,
        "history_interval_seconds": interval,
        "targets": [],
        "errors": [],
    }
    if not prtg.configured:
        snapshot["errors"].append(
            "اتصال PRTG پیکربندی نشده است؛ وضعیت از مانیتورینگ خوانده نشد."
        )

    targets = service_targets(db, service)

    async def fetch(target: dict) -> tuple[dict, list[dict], str]:
        if not prtg.configured:
            return target, [], ""
        try:
            rows = await prtg.sensors_for_ip(target["ip"])
        except PRTGError as exc:
            return target, [], str(exc)
        return target, rows, ""

    results = (
        await asyncio.gather(*(fetch(target) for target in targets))
        if targets
        else []
    )

    start, end = _history_window(hours)
    history_used = 0
    history_blocked = ""

    for target, rows, error in results:
        if error:
            snapshot["errors"].append(f"{target['label']} ({target['ip']}): {error}")
        all_sensors = [_normalize_sensor(row) for row in rows]
        # فقط سنسورهای پینگ و باند؛ بقیهٔ سنسورهای دستگاه نمایش داده نمی‌شوند.
        sensors = [sensor for sensor in all_sensors if sensor["category"]]
        sensors.sort(key=lambda item: 0 if item["category"] == "ping" else 1)

        for sensor in sensors:
            if not prtg.configured:
                sensor["history"] = {}
                continue
            if history_blocked:
                sensor["history"] = {
                    "available": False,
                    "error": history_blocked,
                    "skipped": True,
                }
                continue
            if history_used >= history_budget:
                sensor["history"] = {
                    "available": False,
                    "error": "سقف درخواست تاریخچه در این بررسی پر شد؛ چند لحظه بعد «بررسی مجدد» را بزنید.",
                    "skipped": True,
                }
                continue
            history_used += 1
            try:
                history_rows = await prtg.historic(
                    sensor["id"], start, end, interval
                )
            except PRTGRateLimitError as exc:
                history_blocked = str(exc)
                sensor["history"] = {"available": False, "error": history_blocked}
                snapshot["errors"].append(history_blocked)
                continue
            except PRTGError as exc:
                message = str(exc)
                sensor["history"] = {"available": False, "error": message}
                snapshot["errors"].append(
                    f"تاریخچهٔ {sensor['name'] or 'سنسور'} ({target['ip']}): {message}"
                )
                continue
            if history_rows:
                history_rows = history_rows[-slots:]
            sensor["history"] = analyze_history(
                sensor["category"], history_rows, slot_minutes, hours
            )

        devices = sorted({row["device"] for row in sensors if row["device"]})
        down = sum(1 for row in sensors if row["status_code"] == "5")
        warning = sum(1 for row in sensors if row["status_code"] == "4")
        snapshot["targets"].append(
            {
                **target,
                "sensors": sensors,
                "devices": devices,
                "device_count": len(devices),
                "sensor_count": len(sensors),
                "ignored_sensor_count": len(all_sensors) - len(sensors),
                "down": down,
                "warning": warning,
            }
        )

    snapshot["totals"] = {
        "targets": len(snapshot["targets"]),
        "devices": sum(t["device_count"] for t in snapshot["targets"]),
        "sensors": sum(t["sensor_count"] for t in snapshot["targets"]),
        "ignored_sensors": sum(t["ignored_sensor_count"] for t in snapshot["targets"]),
        "down": sum(t["down"] for t in snapshot["targets"]),
        "warning": sum(t["warning"] for t in snapshot["targets"]),
    }
    return snapshot


# ---------------------------------------------------------------------------
# تحلیل قاعده‌محور (پشتیبان زمانی که مدل در دسترس نیست)
# ---------------------------------------------------------------------------
def _target_state(target: dict) -> str:
    if not target["sensors"]:
        return "بدون سنسور پینگ/باند"
    if target["down"]:
        return "قطع"
    if target["warning"]:
        return "هشدار"
    return "سالم"


def _sensor_history_summary(sensor: dict) -> str:
    history = sensor.get("history") or {}
    if not history:
        return ""
    if not history.get("available"):
        error = history.get("error") or ""
        return f" — تاریخچه در دسترس نیست{' (' + error + ')' if error else ''}"
    if history.get("category") == "ping":
        parts: list[str] = []
        if history.get("avg_ms") is not None:
            parts.append(
                f"میانگین {history.get('avg_ms')}ms، بیشینه {history.get('max_ms')}ms"
            )
        if history.get("jitter_ms") is not None:
            parts.append(f"نوسان {history.get('jitter_ms')}ms")
        if history.get("loss_avg_pct") is not None:
            parts.append(
                f"افت بسته میانگین {history.get('loss_avg_pct')}٪ "
                f"(بیشینه {history.get('loss_max_pct')}٪)"
            )
        parts.append(f"{history.get('timeout_slots', 0)} بازهٔ قطع/بدون پاسخ")
        parts.append(f"دسترسی {history.get('availability_pct', 0)}٪")
        return " — " + "، ".join(parts)
    channels = history.get("channels") or []
    parts = [
        f"{ch.get('name')}: میانگین {ch.get('avg_text')}، بیشینه {ch.get('max_text')}"
        for ch in channels[:2]
    ]
    return (" — " + "؛ ".join(parts)) if parts else ""


def rule_analysis(service: Service, snapshot: dict) -> str:
    targets = snapshot.get("targets") or []
    by_role = {target["role"]: target for target in targets}
    station = by_role.get("station")
    ap = by_role.get("ap") or by_role.get("pop_ap")
    pop_targets = [t for t in targets if str(t["role"]).startswith("pop")]

    lines = [f"تحلیل خودکار وضعیت سرویس {service.code}:", ""]
    historical_issue = False
    for target in targets:
        detail = (
            f" — {target['down']} قطع، {target['warning']} هشدار از {target['sensor_count']} سنسور پینگ/باند"
            if target["sensors"]
            else " — سنسور پینگ یا باندی در مانیتورینگ یافت نشد"
        )
        lines.append(
            f"- {target['label']} ({target['ip']}): {_target_state(target)}{detail}"
        )
        for sensor in target.get("sensors") or []:
            if not sensor.get("category"):
                continue
            lines.append(
                f"   • {sensor.get('category_label') or sensor.get('category')} — "
                f"{sensor.get('name') or 'سنسور'} [{sensor.get('status')}]"
                + _sensor_history_summary(sensor)
            )
            history = sensor.get("history") or {}
            if history.get("available") and history.get("category") == "ping":
                if (
                    (history.get("availability_pct") or 100) < 99.0
                    or (history.get("loss_avg_pct") or 0) > 0
                    or (history.get("timeout_slots") or 0) > 0
                ):
                    historical_issue = True

    station_down = bool(station and station["down"])
    ap_down = bool(ap and ap["down"])
    station_ok = bool(station and station["sensors"] and not station["down"])
    ap_ok = bool(ap and ap["sensors"] and not ap["down"])
    pop_down = any(target["down"] for target in pop_targets)

    lines.append("")
    if station_down and ap_down:
        lines.append(
            "نتیجه: هم‌زمانی قطعی رادیو مشتری و رادیو AP نشان می‌دهد قطعی از سمت پاپ سایت "
            "یا لینک بالادست است، نه آنتن/رادیوی AP مشتری؛ زیرا با قطع پاپ سایت، AP نیز "
            "قطع نمایش داده می‌شود."
        )
    elif station_down:
        lines.append(
            "نتیجه: فقط رادیو مشتری قطع است و رادیو AP سالم است؛ احتمال مشکل در آنتن، "
            "رادیو، برق یا تنظیمات سمت مشتری بیشتر است و سمت پاپ سایت سالم به نظر می‌رسد."
        )
    elif ap_down:
        lines.append(
            "نتیجه: رادیو مشتری سالم است ولی رادیو AP قطع است؛ احتمال مشکل در خود AP، "
            "پورت یا برق آن وجود دارد (نه آنتن مشتری)."
        )
    elif pop_down:
        lines.append(
            "نتیجه: یکی از تجهیزات پاپ سایت قطع است؛ ابتدا وضعیت پاپ سایت و لینک بالادست "
            "بررسی شود."
        )
    elif station_ok and ap_ok:
        lines.append(
            "نتیجه: اتصال رادیویی مشتری و AP سالم است؛ اگر مشتری قطعی دارد، احتمال مشکل "
            "در شبکه/تجهیزات داخلی سمت مشتری یا تنظیمات IP است."
        )
    elif not any(target["sensors"] for target in targets):
        lines.append(
            "نتیجه: برای IPهای ثبت‌شده سنسور پینگ یا باندی پیدا نشد؛ ابتدا صحت IPها و "
            "نام‌گذاری دستگاه در PRTG بررسی شود."
        )
    else:
        lines.append(
            "نتیجه: وضعیت قطعی مشخصی در سنسورها دیده نمی‌شود؛ برای تشخیص دقیق‌تر، وضعیت "
            "را با تاریخچهٔ پشتیبانی و بازدید میدانی تطبیق دهید."
        )

    if historical_issue and not (station_down or ap_down or pop_down):
        lines.append(
            "نکتهٔ تاریخی: وضعیت فعلی سالم است، اما در بازهٔ تحلیل‌شده قطعی یا افت بسته "
            "یا نوسان زیاد در پینگ دیده می‌شود؛ احتمال ناپایداری موقت لینک، تداخل "
            "رادیویی یا مشکل برق وجود دارد."
        )

    if snapshot.get("errors"):
        lines.append("")
        lines.append("هشدارهای جمع‌آوری داده:")
        lines.extend(f"- {error}" for error in snapshot["errors"])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# تاریخچه و تحلیل مدل
# ---------------------------------------------------------------------------
def previous_tickets(
    db: Session, service_id: int, exclude_id: int | None = None, limit: int = 10
) -> list[SupportTicket]:
    query = db.query(SupportTicket).filter(SupportTicket.service_id == service_id)
    if exclude_id is not None:
        query = query.filter(SupportTicket.id != exclude_id)
    return query.order_by(SupportTicket.id.desc()).limit(limit).all()


def customer_tickets(
    db: Session, customer_id: int, limit: int = 100
) -> list[SupportTicket]:
    """درخواست‌های پشتیبانی همهٔ سرویس‌های یک مشتری."""
    return (
        db.query(SupportTicket)
        .join(Service, SupportTicket.service_id == Service.id)
        .filter(Service.customer_id == customer_id)
        .order_by(SupportTicket.id.desc())
        .limit(limit)
        .all()
    )


def person_name(employee: Employee | None) -> str:
    if employee is None:
        return ""
    return (employee.full_name or employee.username or "").strip()


def _history_payload(rows: list[SupportTicket]) -> list[dict]:
    return [
        {
            "problem_type": row.subject,
            "description": row.description,
            "status": TICKET_STATUS_LABELS.get(row.status, row.status),
            "result": row.result,
            "actions_taken": row.actions_taken,
            "done_by": person_name(row.resolver or row.employee),
            "created_at": format_jalali(row.created_at, with_time=True)
            if row.created_at
            else "",
            "resolved_at": format_jalali(row.closed_at, with_time=True)
            if row.closed_at
            else "",
        }
        for row in rows
    ]


def _ai_history(history: dict) -> dict:
    if not isinstance(history, dict) or not history:
        return {}
    if not history.get("available"):
        return {"error": history.get("error", "")}
    if history.get("category") == "ping":
        keys = (
            "category",
            "hours",
            "slot_minutes",
            "slots",
            "samples",
            "avg_ms",
            "min_ms",
            "max_ms",
            "jitter_ms",
            "intra_jitter_ms",
            "loss_avg_pct",
            "loss_max_pct",
            "loss_slots",
            "timeout_slots",
            "availability_pct",
            "downtime_minutes",
        )
        return {key: history.get(key) for key in keys if key in history}
    return {
        "category": history.get("category"),
        "hours": history.get("hours"),
        "channels": [
            {
                "name": channel.get("name"),
                "avg_text": channel.get("avg_text"),
                "max_text": channel.get("max_text"),
                "min_text": channel.get("min_text"),
                "windows": channel.get("windows", []),
            }
            for channel in history.get("channels", [])
        ],
    }


def _ai_snapshot(snapshot: dict) -> dict:
    return {
        "fetched_at": format_jalali(snapshot.get("fetched_at", ""), with_time=True)
        if snapshot.get("fetched_at")
        else "",
        "history_hours": snapshot.get("history_hours"),
        "totals": snapshot.get("totals", {}),
        "errors": snapshot.get("errors", []),
        "targets": [
            {
                "role": target["role"],
                "label": target["label"],
                "ip": target["ip"],
                "source": target.get("source", ""),
                "sensor_count": target["sensor_count"],
                "ignored_sensor_count": target.get("ignored_sensor_count", 0),
                "down": target["down"],
                "warning": target["warning"],
                "sensors": [
                    {
                        "name": sensor.get("name", ""),
                        "device": sensor.get("device", ""),
                        "type": sensor.get("type", ""),
                        "category": sensor.get("category", ""),
                        "status": sensor.get("status", ""),
                        "lastvalue": sensor.get("lastvalue", ""),
                        "message": sensor.get("message", ""),
                        "history": _ai_history(sensor.get("history") or {}),
                    }
                    for sensor in target.get("sensors", [])[:30]
                ],
            }
            for target in snapshot.get("targets", [])
        ],
    }


def monitoring_data_found(snapshot: dict) -> bool:
    """آیا دست‌کم برای یکی از IPهای سرویس سنسور پینگ/باند پیدا شد؟"""
    return any(
        target.get("sensors") for target in (snapshot.get("targets") or [])
    )


def no_data_analysis(service: Service, snapshot: dict) -> str:
    targets = snapshot.get("targets") or []
    lines = [
        f"دادهٔ مانیتورینگ برای سرویس {service.code} پیدا نشد؛ تحلیلی انجام نشد.",
        "",
    ]
    if targets:
        lines.append("IPهای بررسی‌شده و نتیجه:")
        for target in targets:
            if target.get("sensors"):
                lines.append(
                    f"- {target['label']} ({target['ip']}): {target['sensor_count']} سنسور پینگ/باند"
                )
            else:
                lines.append(
                    f"- {target['label']} ({target['ip']}): سنسور پینگ یا باندی در مانیتورینگ پیدا نشد"
                )
        lines.append("")
    else:
        lines.append("برای این سرویس IP ثبت‌شده‌ای وجود ندارد.")
        lines.append("")
    if not snapshot.get("prtg_configured"):
        lines.append("اتصال PRTG پیکربندی نشده است.")
    lines.append(
        "برای رفع این حالت، صحت IPهای ثبت‌شدهٔ سرویس و نام‌گذاری دستگاه و سنسورهای "
        "پینگ/باند در PRTG بررسی شود. تا پیدا شدن دادهٔ مانیتورینگ، تشخیص و پیشنهاد "
        "اقدام خودکار داده نمی‌شود."
    )
    return "\n".join(lines)


async def analyze(
    db: Session, service: Service, snapshot: dict, exclude_id: int | None = None
) -> tuple[str, str]:
    """تحلیل وضعیت با مدل؛ در نبود دادهٔ مانیتورینگ تحلیلی انجام نمی‌شود."""
    if not monitoring_data_found(snapshot):
        return no_data_analysis(service, snapshot), ""
    fallback = rule_analysis(service, snapshot)
    if not ai.configured:
        return fallback, "مدل هوش مصنوعی پیکربندی نشده است؛ تحلیل قاعده‌محور ذخیره شد."

    payload = {
        "service": {
            "code": service.code,
            "customer": service.customer.display_name if service.customer else "",
            "pop_site": service.pop_site.name if service.pop_site else "",
            "service_type": service.service_type,
            "medium": service.medium,
            "bandwidth_mbps": service.bandwidth_mbps,
            "station_ip": service.station_ip or "",
            "ap_ip": service.ap_ip or "",
            "radio_model": service.radio_model,
            "address": service.address,
        },
        "monitoring": _ai_snapshot(snapshot),
        "previous_support": _history_payload(
            previous_tickets(db, service.id, exclude_id=exclude_id)
        ),
    }
    prompt = (
        "اطلاعات سرویس، وضعیت فعلی و تاریخچهٔ دو روز گذشتهٔ سنسورهای پینگ و باند "
        "مانیتورینگ و تاریخچهٔ پشتیبانی این سرویس را در ادامه می‌بینی. وضعیت فعلی "
        "مشتری را تحلیل کن و تشخیص بده مشکل از کدام بخش شبکه است؛ سپس با توجه به "
        "روند تاریخی و اقدامات قبلی، پیشنهاد رفع مشکل بده.\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    try:
        text = await ai.chat([{"role": "user", "content": prompt}], system=SYSTEM_PROMPT)
    except AIError as exc:
        return fallback, f"مدل پاسخ نداد ({exc})؛ تحلیل قاعده‌محور ذخیره شد."
    if not text.strip():
        return fallback, "پاسخ مدل خالی بود؛ تحلیل قاعده‌محور ذخیره شد."
    return text.strip(), ""


# ---------------------------------------------------------------------------
# عملیات درخواست پشتیبانی
# ---------------------------------------------------------------------------
async def open_ticket(
    db: Session, service: Service, employee: Employee, subject: str, description: str
) -> SupportTicket:
    ticket = SupportTicket(
        service_id=service.id,
        customer_id=service.customer_id,
        employee_id=employee.id,
        subject=(subject or "").strip() or f"درخواست پشتیبانی سرویس {service.code}",
        description=(description or "").strip(),
        status="open",
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    await run_check(db, ticket, employee)
    return ticket


async def run_check(
    db: Session, ticket: SupportTicket, employee: Employee
) -> SupportCheck:
    service = db.get(Service, ticket.service_id)
    if service is None:
        raise ValueError("سرویس این درخواست پیدا نشد")
    snapshot = await collect_snapshot(db, service)
    analysis, note = await analyze(db, service, snapshot, exclude_id=ticket.id)
    if note:
        snapshot["errors"] = [*snapshot.get("errors", []), note]
    prtg_ok = (
        bool(prtg.configured)
        and monitoring_data_found(snapshot)
        and not any(
            error
            for error in snapshot.get("errors", [])
            if not error.startswith("مدل")
        )
    )
    check = SupportCheck(
        ticket_id=ticket.id,
        employee_id=employee.id,
        prtg_ok=prtg_ok,
        analysis=analysis,
        snapshot=json.dumps(snapshot, ensure_ascii=False),
    )
    db.add(check)
    ticket.updated_at = utcnow()
    db.commit()
    db.refresh(check)
    return check


def load_snapshot(check: SupportCheck | None) -> dict:
    if check is None or not check.snapshot:
        return {}
    try:
        data = json.loads(check.snapshot)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record_resolution(
    db: Session,
    ticket: SupportTicket,
    result: str,
    actions: str,
    status: str,
    employee: Employee | None = None,
) -> SupportTicket:
    """ثبت نتیجه و اقدامات انجام‌شده برای استفاده در پشتیبانی‌های بعدی."""
    status = status if status in TICKET_STATUS_LABELS else "resolved"
    ticket.result = (result or "").strip()
    ticket.actions_taken = (actions or "").strip()
    if employee is not None:
        ticket.resolver_id = employee.id
    ticket.status = status
    ticket.closed_at = utcnow() if status == "resolved" else None
    ticket.updated_at = utcnow()
    db.commit()
    db.refresh(ticket)
    return ticket

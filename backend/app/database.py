"""موتور دیتابیس، نشست SQLAlchemy و بازنشانی یک‌بارهٔ ساختار قدیمی."""
from __future__ import annotations

from sqlalchemy import create_engine, inspect as sa_inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


_url = settings.database_url
_engine_kwargs: dict = {"pool_pre_ping": True, "future": True}
if _url.startswith("sqlite"):
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    _engine_kwargs.update(pool_size=5, max_overflow=10)

engine = create_engine(_url, **_engine_kwargs)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# بازنشانی نسخهٔ قبلی
# سامانه به «دستیار پشتیبانی مبتنی بر سرویس» تغییر کرده و جدول‌های فرایندهای
# قبلی (PRTG، حادثه، چت، کیفیت و ...) حذف می‌شوند. فقط حساب‌های کارمندان
# حفظ می‌شوند. این کار یک‌بار و با ثبت نسخه در جدول app_schema انجام می‌شود.
# ---------------------------------------------------------------------------
SCHEMA_VERSION = "support_v2"

LEGACY_TABLES = [
    "incident_alarms",
    "incident_actions",
    "followups",
    "annotations",
    "alarms",
    "metric_anomalies",
    "prtg_nodes",
    "incidents",
    "devices",
    "links",
    "topology_edges",
    "baselines",
    "classifier_state",
    "cause_categories",
    "action_types",
    "conversations",
    "messages",
    "audit_logs",
    "quality_reviews",
    "sites",
    "services",
    "service_ips",
    "customers",
    "chat_messages",
    "pop_sites",
]

# کلید قفل مشترک برای هماهنگ‌کردن ساخت جدول‌ها بین چند پروسه
_INIT_LOCK_KEY = 741852963


def _reset_legacy_schema(conn) -> None:
    if engine.dialect.name == "postgresql":
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS app_schema ("
                "version TEXT PRIMARY KEY, "
                "applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
        )
    else:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS app_schema ("
                "version TEXT PRIMARY KEY, applied_at TEXT)"
            )
        )
    already = conn.execute(
        text("SELECT 1 FROM app_schema WHERE version = :version"),
        {"version": SCHEMA_VERSION},
    ).first()
    if already:
        return
    for table in LEGACY_TABLES:
        suffix = " CASCADE" if engine.dialect.name == "postgresql" else ""
        conn.execute(text(f'DROP TABLE IF EXISTS "{table}"{suffix}'))
    conn.execute(
        text("INSERT INTO app_schema (version) VALUES (:version)"),
        {"version": SCHEMA_VERSION},
    )


def _ensure_columns(conn) -> None:
    """افزودن ستون‌های جدید به جدول‌های موجود، بدون پاک‌کردن داده‌ها."""
    inspector = sa_inspect(conn)
    tables = set(inspector.get_table_names())
    if "services" in tables:
        columns = {column["name"] for column in inspector.get_columns("services")}
        if "ap_ip" not in columns:
            conn.execute(text("ALTER TABLE services ADD COLUMN ap_ip VARCHAR(64)"))
    if "employees" in tables:
        columns = {column["name"] for column in inspector.get_columns("employees")}
        if "group_id" not in columns:
            conn.execute(text("ALTER TABLE employees ADD COLUMN group_id INTEGER"))
    if "ip_ranges" in tables:
        columns = {column["name"] for column in inspector.get_columns("ip_ranges")}
        if "group_id" not in columns:
            conn.execute(text("ALTER TABLE ip_ranges ADD COLUMN group_id INTEGER"))
        if "service_id" not in columns:
            conn.execute(text("ALTER TABLE ip_ranges ADD COLUMN service_id INTEGER"))
        if "range_type" not in columns:
            conn.execute(
                text(
                    "ALTER TABLE ip_ranges ADD COLUMN range_type VARCHAR(20) "
                    "NOT NULL DEFAULT 'private'"
                )
            )
    if "tickets" in tables:
        columns = {column["name"] for column in inspector.get_columns("tickets")}
        if "service_id" not in columns:
            conn.execute(text("ALTER TABLE tickets ADD COLUMN service_id INTEGER"))
    if "ip_assignments" in tables:
        columns = {column["name"] for column in inspector.get_columns("ip_assignments")}
        if "subnet_id" not in columns:
            conn.execute(text("ALTER TABLE ip_assignments ADD COLUMN subnet_id INTEGER"))
    if "support_tickets" in tables:
        columns = {column["name"] for column in inspector.get_columns("support_tickets")}
        if "resolver_id" not in columns:
            conn.execute(
                text("ALTER TABLE support_tickets ADD COLUMN resolver_id INTEGER")
            )
    if "user_groups" in tables:
        columns = {column["name"] for column in inspector.get_columns("user_groups")}
        if "call_queue_id" not in columns:
            conn.execute(
                text("ALTER TABLE user_groups ADD COLUMN call_queue_id INTEGER")
            )


def init_db() -> None:
    """حذف ساختار قدیمی (یک‌بار) و ساخت جدول‌های جدید، ایمن در برابر اجرای هم‌زمان."""
    from . import models  # noqa: F401  # ثبت مدل‌ها

    is_postgres = engine.dialect.name == "postgresql"
    with engine.connect() as guard:
        if is_postgres:
            guard.execute(text("SELECT pg_advisory_lock(:key)"), {"key": _INIT_LOCK_KEY})
            guard.commit()
        try:
            with engine.begin() as conn:
                _reset_legacy_schema(conn)
            Base.metadata.create_all(bind=engine)
            with engine.begin() as conn:
                _ensure_columns(conn)
        finally:
            if is_postgres:
                guard.execute(
                    text("SELECT pg_advisory_unlock(:key)"), {"key": _INIT_LOCK_KEY}
                )
                guard.commit()

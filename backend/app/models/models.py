"""مدل‌های داده سامانه پشتیبانی — مشتریان، سرویس‌ها، پاپ سایت‌ها و گفتگو."""
from __future__ import annotations

import datetime as dt
import ipaddress

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from ..database import Base


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


TICKET_STATUS_LABELS = {
    "open": "باز",
    "in_progress": "در حال بررسی",
    "resolved": "رفع شده",
}

CALL_STATUS_LABELS = {
    "ringing": "در انتظار پاسخ",
    "answered": "پاسخ داده شد",
    "completed": "خاتمه یافته",
    "missed": "پاسخ داده نشد",
}

# برچسب‌های قدیمی نقش‌ها؛ نقش‌های جدید در جدول ip_roles ذخیره و از تنظیمات مدیریت می‌شوند.
IP_ROLE_LABELS = {
    "ap": "آنتن AP",
    "station": "آنتن ST",
    "router": "روتر مشتری",
    "switch": "سوئیچ",
    "server": "سرور",
    "camera": "دوربین",
    "other": "سایر",
}


class Customer(Base):
    """مشتری؛ یک جدول برای هر دو نوع حقوقی (شرکتی) و حقیقی (شخصی)."""

    __tablename__ = "customers"

    id = Column(Integer, primary_key=True)
    code = Column(String(40), nullable=False, unique=True, index=True)  # کد یکتای مشتری
    type = Column(String(20), nullable=False, default="individual", index=True)  # legal | individual
    status = Column(String(20), nullable=False, default="active")  # active | inactive

    # ---- مشترک هر دو نوع ----
    alias = Column(String(255), default="")  # نام مستعار
    national_id = Column(String(30), default="")  # کد ملی / شناسه ملی
    address = Column(Text, default="")
    postal_code = Column(String(20), default="")

    # ---- حقوقی (شرکتی) ----
    company_name = Column(String(255), default="")
    company_alias = Column(String(255), default="")  # نام مستعار شرکت
    technical_contact = Column(String(255), default="")  # شخص فنی
    contact_person = Column(String(255), default="")  # شخص
    phone = Column(String(50), default="")  # شماره تماس
    economic_code = Column(String(50), default="")  # کد اقتصادی
    registration_no = Column(String(50), default="")  # کد ثبت
    registration_date = Column(String(30), default="")  # تاریخ ثبت

    # ---- حقیقی (شخصی) ----
    first_name = Column(String(120), default="")
    middle_name = Column(String(120), default="")
    last_name = Column(String(120), default="")
    full_name = Column(String(255), default="")
    mobile = Column(String(50), default="")  # شماره همراه
    work_phone = Column(String(50), default="")  # شماره محل کار
    gender = Column(String(20), default="")  # male | female | other
    job = Column(String(150), default="")  # شغل
    father_name = Column(String(150), default="")

    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    services = relationship(
        "Service", back_populates="customer", cascade="all, delete-orphan"
    )
    tickets = relationship(
        "Ticket",
        back_populates="customer",
        cascade="all, delete-orphan",
        order_by="Ticket.id.desc()",
    )

    @property
    def display_name(self) -> str:
        if self.type == "legal":
            return self.company_name or self.alias or self.code or ""
        return self.full_name or " ".join(
            part for part in (self.first_name, self.last_name) if part
        ) or self.code or ""

    @property
    def type_label(self) -> str:
        return {"legal": "حقوقی (شرکتی)", "individual": "حقیقی (شخصی)"}.get(
            self.type, self.type or ""
        )


class PopSite(Base):
    """پاپ سایت؛ محل ارائهٔ سرویس به مشتریان."""

    __tablename__ = "pop_sites"

    id = Column(Integer, primary_key=True)
    name = Column(String(150), nullable=False, index=True)  # نام
    address = Column(Text, default="")  # آدرس
    location = Column(String(255), default="")  # لوکیشن
    responsible = Column(String(150), default="")  # شخص مسئول
    mobile = Column(String(50), default="")  # شماره همراه
    link_type = Column(String(100), default="")  # نوع لینک
    ip_ap = Column(String(64), default="")  # IP AP
    ip_station = Column(String(64), default="")  # IP Station
    ip_switch = Column(String(64), default="")  # IP Switch
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    services = relationship("Service", back_populates="pop_site")

    @property
    def display_name(self) -> str:
        return self.name or f"پاپ سایت #{self.id}"

    @property
    def ip_list(self) -> list[str]:
        return [value for value in (self.ip_ap, self.ip_station, self.ip_switch) if value]


class Service(Base):
    """سرویس مشتری؛ هر سرویس فقط به یک مشتری تعلق دارد."""

    __tablename__ = "services"

    id = Column(Integer, primary_key=True)
    code = Column(String(60), nullable=False, unique=True, index=True)  # کد یکتا (همسان با CRM)
    customer_id = Column(
        Integer, ForeignKey("customers.id"), nullable=False, index=True
    )
    pop_site_id = Column(
        Integer, ForeignKey("pop_sites.id"), nullable=True, index=True
    )  # پاپ سایت ارائه‌دهندهٔ سرویس
    archive_no = Column(String(60), default="")  # شماره بایگانی
    contract_physical = Column(String(150), default="")  # فیزیک قرارداد
    medium = Column(String(100), default="")  # بستر ارتباطی
    service_type = Column(String(100), default="")  # نوع سرویس
    bandwidth_mbps = Column(Integer, default=0)  # پهنای باند (مگ)
    ip_count = Column(Integer, default=0)  # تعداد IP
    start_date = Column(String(30), default="")  # شروع سرویس
    technical_approved = Column(Boolean, default=False)  # تایید فنی
    sales_approved = Column(Boolean, default=False)  # تاییدیه فروش
    finance_approved = Column(Boolean, default=False)  # تایید مالی
    reseller = Column(String(150), default="")  # ریسلر
    station_ip = Column(String(64), unique=True, nullable=True, index=True)  # IP Station (یکتا)
    ap_ip = Column(String(64), default="")  # IP رادیو AP
    radio_model = Column(String(150), default="")  # Radio Station Model
    ap_owner = Column(String(150), default="")  # AP مالکیت
    station_owner = Column(String(150), default="")  # station مالکیت
    address = Column(Text, default="")
    form_no = Column(String(60), default="")  # شماره فرم
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    customer = relationship("Customer", back_populates="services")
    pop_site = relationship("PopSite", back_populates="services")
    static_ips = relationship(
        "ServiceIP",
        back_populates="service",
        cascade="all, delete-orphan",
        order_by="ServiceIP.id",
    )
    contacts = relationship(
        "ServiceContact",
        back_populates="service",
        cascade="all, delete-orphan",
        order_by="ServiceContact.id",
    )

    @property
    def static_ip_list(self) -> list[str]:
        return [row.ip for row in self.static_ips]

    @property
    def approvals(self) -> int:
        return sum(
            1
            for value in (self.technical_approved, self.sales_approved, self.finance_approved)
            if value
        )


class ServiceIP(Base):
    """IP استاتیک سرویس؛ تعداد نامحدود برای هر سرویس."""

    __tablename__ = "service_ips"

    id = Column(Integer, primary_key=True)
    service_id = Column(
        Integer, ForeignKey("services.id"), nullable=False, index=True
    )
    ip = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    service = relationship("Service", back_populates="static_ips")

    __table_args__ = (
        UniqueConstraint("service_id", "ip", name="uq_service_ip"),
    )


class ServiceContact(Base):
    """رابط سرویس (نام و شماره تماس)؛ تعداد نامحدود برای هر سرویس."""

    __tablename__ = "service_contacts"

    id = Column(Integer, primary_key=True)
    service_id = Column(
        Integer,
        ForeignKey("services.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(150), default="")
    phone = Column(String(50), default="", index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    service = relationship("Service", back_populates="contacts")


class IPRole(Base):
    """نقش IP (مثلاً روتر 2، آنتن AP)؛ گزینه‌های آن از تنظیمات مدیریت IP قابل تغییر است."""

    __tablename__ = "ip_roles"

    id = Column(Integer, primary_key=True)
    code = Column(String(40), nullable=False, unique=True, index=True)
    label = Column(String(120), nullable=False, unique=True)
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class IPGroup(Base):
    """گروه رنج‌های IP (مثل phpIPAM)؛ رنج‌ها داخل گروه دسته‌بندی می‌شوند."""

    __tablename__ = "ip_groups"

    id = Column(Integer, primary_key=True)
    name = Column(String(150), nullable=False, unique=True, index=True)
    description = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    ranges = relationship(
        "IPRange",
        back_populates="group",
        order_by="IPRange.id",
    )


class IPRange(Base):
    """رنج IP (مثلاً /24)؛ شبکه، برادکست و پیشوند خودکار محاسبه می‌شوند."""

    __tablename__ = "ip_ranges"

    id = Column(Integer, primary_key=True)
    cidr = Column(String(64), nullable=False, unique=True, index=True)
    network = Column(String(64), default="")
    broadcast = Column(String(64), default="")
    prefix = Column(Integer, default=24)
    group_id = Column(
        Integer, ForeignKey("ip_groups.id"), nullable=True, index=True
    )  # گروه رنج (اختیاری)
    customer_id = Column(
        Integer, ForeignKey("customers.id"), nullable=True, index=True
    )  # مالک رنج (اختیاری)
    service_id = Column(
        Integer, ForeignKey("services.id"), nullable=True, index=True
    )  # سرویس مشتری که این سابنت به آن اختصاص یافته (اختیاری)
    range_type = Column(
        String(20), nullable=False, default="private", server_default="private"
    )  # public | private
    notes = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    group = relationship("IPGroup", back_populates="ranges")
    customer = relationship("Customer")
    service = relationship("Service")
    assignments = relationship(
        "IPAssignment",
        back_populates="range",
        cascade="all, delete-orphan",
        order_by="IPAssignment.id",
    )
    subnets = relationship(
        "IPSubnet",
        back_populates="range",
        cascade="all, delete-orphan",
        order_by="IPSubnet.id",
    )


class IPSubnet(Base):
    """سابنت اختصاص‌یافته از یک رنج (مثلاً /29 از /24) به مشتری و سرویس."""

    __tablename__ = "ip_subnets"

    id = Column(Integer, primary_key=True)
    range_id = Column(
        Integer,
        ForeignKey("ip_ranges.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cidr = Column(String(64), nullable=False, unique=True, index=True)
    network = Column(String(64), default="")
    broadcast = Column(String(64), default="")
    prefix = Column(Integer, default=29)
    customer_id = Column(
        Integer, ForeignKey("customers.id"), nullable=False, index=True
    )
    service_id = Column(
        Integer, ForeignKey("services.id"), nullable=False, index=True
    )
    note = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    range = relationship("IPRange", back_populates="subnets")
    customer = relationship("Customer")
    service = relationship("Service")
    assignments = relationship(
        "IPAssignment",
        back_populates="subnet",
        order_by="IPAssignment.id",
        passive_deletes=True,
    )

    @property
    def total_ips(self) -> int:
        """تعداد کل آدرس‌های سابنت (مثلاً /29 = ۸)."""
        try:
            return ipaddress.ip_network(self.cidr, strict=False).num_addresses
        except ValueError:
            return 2 ** max(0, 32 - (self.prefix or 32))


class IPAssignment(Base):
    """اختصاص یک IP از رنج به مشتری و سرویس با نقش مشخص (AP، ST، روتر و ...)."""

    __tablename__ = "ip_assignments"

    id = Column(Integer, primary_key=True)
    range_id = Column(
        Integer,
        ForeignKey("ip_ranges.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ip = Column(String(64), nullable=False, unique=True, index=True)
    role = Column(String(30), default="other")  # کد نقش از ip_roles یا نقش‌های قدیمی؛ خالی = بدون نقش
    subnet_id = Column(
        Integer, ForeignKey("ip_subnets.id", ondelete="CASCADE"), nullable=True, index=True
    )  # سابنت اختصاص‌یافته (اختیاری)
    customer_id = Column(
        Integer, ForeignKey("customers.id"), nullable=False, index=True
    )
    service_id = Column(
        Integer, ForeignKey("services.id"), nullable=False, index=True
    )
    note = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    range = relationship("IPRange", back_populates="assignments")
    subnet = relationship("IPSubnet", back_populates="assignments")
    customer = relationship("Customer")
    service = relationship("Service")

    @property
    def role_label(self) -> str:
        return IP_ROLE_LABELS.get(self.role, self.role or "")


class CallQueue(Base):
    """صف تماس Issabel؛ شمارهٔ صف تماس‌های ورودی را به گروه کاربری وصل می‌کند."""

    __tablename__ = "call_queues"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, unique=True)
    number = Column(String(40), nullable=False, unique=True, index=True)  # شماره صف در ایزابل
    description = Column(Text, default="")
    active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    groups = relationship("UserGroup", back_populates="call_queue")


class UserGroup(Base):
    """گروه کاربری؛ دسترسی هر منو و صف تماس اعضای گروه."""

    __tablename__ = "user_groups"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, unique=True)
    permissions = Column(Text, default="{}")  # JSON: {menu: read|write}
    call_queue_id = Column(
        Integer, ForeignKey("call_queues.id"), nullable=True, index=True
    )  # صف تماس اعضای گروه (اختیاری)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    employees = relationship("Employee", back_populates="group")
    call_queue = relationship("CallQueue", back_populates="groups")


class Employee(Base):
    """کارمند سامانه با دسترسی به پنل ادمین یا پنل کارمند."""

    __tablename__ = "employees"

    id = Column(Integer, primary_key=True)
    username = Column(String(80), nullable=False, unique=True, index=True)
    full_name = Column(String(255), default="")
    role = Column(String(20), default="agent")  # admin | agent
    phone = Column(String(50), default="")
    group_id = Column(
        Integer, ForeignKey("user_groups.id"), nullable=True, index=True
    )
    password_hash = Column(String(255), nullable=False)
    active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    last_login_at = Column(DateTime(timezone=True), nullable=True)

    group = relationship("UserGroup", back_populates="employees")


class SupportTicket(Base):
    """درخواست پشتیبانی یک سرویس؛ تحلیل وضعیت، اقدامات و تاریخچهٔ بررسی‌ها."""

    __tablename__ = "support_tickets"

    id = Column(Integer, primary_key=True)
    service_id = Column(
        Integer, ForeignKey("services.id"), nullable=False, index=True
    )
    customer_id = Column(
        Integer, ForeignKey("customers.id"), nullable=False, index=True
    )
    employee_id = Column(
        Integer, ForeignKey("employees.id"), nullable=True, index=True
    )
    resolver_id = Column(
        Integer, ForeignKey("employees.id"), nullable=True, index=True
    )  # کارمند ثبت‌کنندهٔ نتیجه و اقدامات
    subject = Column(String(255), default="")
    description = Column(Text, default="")  # شرح مشکل اعلامی
    status = Column(String(20), default="open", index=True)  # open | in_progress | resolved
    result = Column(Text, default="")  # نتیجهٔ نهایی
    actions_taken = Column(Text, default="")  # اقدامات انجام‌شده
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    closed_at = Column(DateTime(timezone=True), nullable=True)

    service = relationship("Service")
    customer = relationship("Customer")
    employee = relationship("Employee", foreign_keys=[employee_id])
    resolver = relationship("Employee", foreign_keys=[resolver_id])
    checks = relationship(
        "SupportCheck",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="SupportCheck.id",
    )

    @property
    def status_label(self) -> str:
        return TICKET_STATUS_LABELS.get(self.status, self.status or "")

    @property
    def is_resolved(self) -> bool:
        return self.status == "resolved"

    @property
    def done_by_name(self) -> str:
        person = self.resolver or self.employee
        if person is None:
            return ""
        return (person.full_name or person.username or "").strip()


class SupportCheck(Base):
    """هر بار بررسی مانیتورینگ برای یک درخواست پشتیبانی."""

    __tablename__ = "support_checks"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(
        Integer, ForeignKey("support_tickets.id"), nullable=False, index=True
    )
    employee_id = Column(
        Integer, ForeignKey("employees.id"), nullable=True, index=True
    )
    prtg_ok = Column(Boolean, default=False)  # آیا دادهٔ مانیتورینگ کامل خوانده شد
    analysis = Column(Text, default="")  # تحلیل مدل / قاعده‌محور
    snapshot = Column(Text, default="")  # JSON وضعیت سنسورها
    created_at = Column(DateTime(timezone=True), default=utcnow)

    ticket = relationship("SupportTicket", back_populates="checks")
    employee = relationship("Employee")


ticket_queue_members = Table(
    "ticket_queue_members",
    Base.metadata,
    Column(
        "queue_id",
        Integer,
        ForeignKey("ticket_queues.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "employee_id",
        Integer,
        ForeignKey("employees.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class TicketQueue(Base):
    """صف تیکت؛ کارمندان عضو صف، تیکت‌های آن صف را می‌بینند و جابه‌جا می‌کنند."""

    __tablename__ = "ticket_queues"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, unique=True)
    description = Column(Text, default="")
    active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    members = relationship("Employee", secondary=ticket_queue_members, lazy="selectin")


class TicketStatus(Base):
    """وضعیت تیکت؛ قابل تنظیم توسط مدیر سامانه."""

    __tablename__ = "ticket_statuses"

    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False, unique=True)
    color = Column(String(20), default="gray")  # gray|blue|green|orange|red|purple
    is_closed = Column(Boolean, default=False)
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class Ticket(Base):
    """تیکت مشتری؛ هر تیکت به یک مشتری و یک صف تعلق دارد."""

    __tablename__ = "tickets"

    id = Column(Integer, primary_key=True)
    customer_id = Column(
        Integer, ForeignKey("customers.id"), nullable=False, index=True
    )
    queue_id = Column(
        Integer, ForeignKey("ticket_queues.id"), nullable=False, index=True
    )
    status_id = Column(
        Integer, ForeignKey("ticket_statuses.id"), nullable=False, index=True
    )
    created_by = Column(
        Integer, ForeignKey("employees.id"), nullable=True, index=True
    )
    service_id = Column(
        Integer, ForeignKey("services.id"), nullable=True, index=True
    )  # سرویس مشتری (اختیاری)
    subject = Column(String(255), default="")
    description = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    customer = relationship("Customer", back_populates="tickets")
    service = relationship("Service")
    queue = relationship("TicketQueue")
    status = relationship("TicketStatus")
    creator = relationship("Employee", foreign_keys=[created_by])
    comments = relationship(
        "TicketComment",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="TicketComment.id",
    )
    events = relationship(
        "TicketEvent",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="TicketEvent.id",
    )
    attachments = relationship(
        "TicketAttachment",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="TicketAttachment.id",
    )


class TicketComment(Base):
    """نظر کارمند روی تیکت."""

    __tablename__ = "ticket_comments"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(
        Integer, ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id = Column(
        Integer, ForeignKey("employees.id"), nullable=True, index=True
    )
    body = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)

    ticket = relationship("Ticket", back_populates="comments")
    employee = relationship("Employee")
    attachments = relationship(
        "TicketAttachment",
        back_populates="comment",
        cascade="all, delete-orphan",
        order_by="TicketAttachment.id",
    )


class TicketAttachment(Base):
    """فایل ضمیمهٔ تیکت یا نظر؛ comment_id خالی یعنی ضمیمهٔ شرح اولیهٔ تیکت."""

    __tablename__ = "ticket_attachments"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(
        Integer, ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    comment_id = Column(
        Integer,
        ForeignKey("ticket_comments.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    employee_id = Column(
        Integer, ForeignKey("employees.id"), nullable=True, index=True
    )
    filename = Column(String(255), nullable=False)
    stored_name = Column(String(255), nullable=False)
    content_type = Column(String(150), default="")
    size = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    ticket = relationship("Ticket", back_populates="attachments")
    comment = relationship("TicketComment", back_populates="attachments")
    employee = relationship("Employee")


class TicketEvent(Base):
    """رویداد ورک‌فلو تیکت: ایجاد، نظر، تغییر صف و تغییر وضعیت."""

    __tablename__ = "ticket_events"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(
        Integer, ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id = Column(
        Integer, ForeignKey("employees.id"), nullable=True, index=True
    )
    action = Column(String(30), default="")  # created|comment|queue|status
    note = Column(Text, default="")
    from_queue = Column(String(150), default="")
    to_queue = Column(String(150), default="")
    from_status = Column(String(150), default="")
    to_status = Column(String(150), default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)

    ticket = relationship("Ticket", back_populates="events")
    employee = relationship("Employee")


class ChatMessage(Base):
    """پیام گفتگوی کارمند با مدل هوش مصنوعی در پنل."""

    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True)
    employee_id = Column(
        Integer, ForeignKey("employees.id"), nullable=False, index=True
    )
    role = Column(String(20), nullable=False)  # user | assistant
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    employee = relationship("Employee")


class PhoneCall(Base):
    """تماس تلفنی ورودی از ایزابل یا ثبت دستی: تماس‌گیرنده، صف، مشتری، سرویس و خلاصه مکالمه."""

    __tablename__ = "phone_calls"

    id = Column(Integer, primary_key=True)
    caller_number = Column(String(64), default="", index=True)  # شماره یکدست‌شده
    raw_caller = Column(String(120), default="")  # شماره خام دریافتی از ایزابل
    queue_number = Column(String(40), default="")  # شماره صف دریافتی
    call_queue_id = Column(
        Integer, ForeignKey("call_queues.id"), nullable=True, index=True
    )
    source = Column(String(20), default="issabel")  # issabel | manual
    external_id = Column(String(120), default="", index=True)  # شناسه یکتای تماس در ایزابل
    customer_id = Column(
        Integer, ForeignKey("customers.id"), nullable=True, index=True
    )
    service_id = Column(
        Integer, ForeignKey("services.id"), nullable=True, index=True
    )
    support_ticket_id = Column(
        Integer, ForeignKey("support_tickets.id"), nullable=True, index=True
    )
    employee_id = Column(
        Integer, ForeignKey("employees.id"), nullable=True, index=True
    )  # کارمندی که تماس را پاسخ داد
    status = Column(String(20), default="ringing", index=True)  # ringing | answered | completed | missed
    summary = Column(Text, default="")  # خلاصه مکالمه / توضیح تماس
    created_at = Column(DateTime(timezone=True), default=utcnow)
    answered_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    call_queue = relationship("CallQueue")
    customer = relationship("Customer")
    service = relationship("Service")
    support_ticket = relationship("SupportTicket")
    employee = relationship("Employee")

    @property
    def status_label(self) -> str:
        return CALL_STATUS_LABELS.get(self.status, self.status or "")

    @property
    def is_unknown(self) -> bool:
        return self.customer_id is None

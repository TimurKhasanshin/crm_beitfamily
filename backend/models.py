import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def gen_uuid() -> str:
    return str(uuid.uuid4())


# ─── Agent (user) ────────────────────────────────────────────────────────────

class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    phone: Mapped[str] = mapped_column(String, nullable=True)
    hashed_password: Mapped[str] = mapped_column(String, nullable=False)
    company: Mapped[str] = mapped_column(String, nullable=True)
    role: Mapped[str] = mapped_column(String, default="agent")      # agent | manager | admin
    experience_years: Mapped[int] = mapped_column(Integer, nullable=True)
    avatar_url: Mapped[str] = mapped_column(String, nullable=True)
    preferred_address_lang: Mapped[str] = mapped_column(String, default="en")  # en | ru | he
    preferred_lang: Mapped[str] = mapped_column(String, default="ru")  # язык интерфейса и писем: ru | en | he
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    properties: Mapped[list["Property"]] = relationship(back_populates="agent")
    showings: Mapped[list["Showing"]] = relationship(back_populates="agent")


# ─── PasswordResetToken (восстановление пароля по email) ──────────────────────

class PasswordResetToken(Base):
    """
    Одноразовый токен сброса пароля. Отправляется агенту на email в виде ссылки.
    Действует ограниченное время (settings.reset_token_expire_minutes) и
    аннулируется после использования (used=True).
    """
    __tablename__ = "password_reset_tokens"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), nullable=False, index=True)
    token: Mapped[str] = mapped_column(String, unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    agent: Mapped["Agent"] = relationship("Agent", foreign_keys=[agent_id])


# ─── Property ────────────────────────────────────────────────────────────────

class Property(Base):
    __tablename__ = "properties"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), nullable=False)

    # ── Identification ───────────────────────────────────────────────────────
    title: Mapped[str] = mapped_column(String, nullable=False)
    property_type: Mapped[str] = mapped_column(String, nullable=True)
    # apartment | duplex | garden_apt | penthouse | rooftop | cottage | villa | studio | commercial
    deal_type: Mapped[str] = mapped_column(String, nullable=False)   # sale | rent
    status: Mapped[str] = mapped_column(String, default="active")    # active | sold | rented | off_market

    # ── Location ─────────────────────────────────────────────────────────────
    address: Mapped[str] = mapped_column(String, nullable=False)       # основной адрес (en)
    address_ru: Mapped[str] = mapped_column(String, nullable=True)     # адрес на русском
    address_he: Mapped[str] = mapped_column(String, nullable=True)     # адрес на иврите
    city: Mapped[str] = mapped_column(String, nullable=False)
    city_ru: Mapped[str] = mapped_column(String, nullable=True)
    city_he: Mapped[str] = mapped_column(String, nullable=True)
    neighborhood: Mapped[str] = mapped_column(String, nullable=True)
    house_number: Mapped[str] = mapped_column(String, nullable=True)   # номер дома (строка — бывает «12/3»), не выгружается
    apt_number: Mapped[str] = mapped_column(String, nullable=True)     # номер квартиры (строка — бывает «5/2»), не выгружается
    latitude: Mapped[float] = mapped_column(Float, nullable=True)
    longitude: Mapped[float] = mapped_column(Float, nullable=True)

    # ── Price ────────────────────────────────────────────────────────────────
    price: Mapped[float] = mapped_column(Float, nullable=False)
    price_currency: Mapped[str] = mapped_column(String, default="ILS")
    price_per_sqm: Mapped[float] = mapped_column(Float, nullable=True)   # calculated
    arnona: Mapped[float] = mapped_column(Float, nullable=True)          # municipal tax / month
    vaad_bayit: Mapped[float] = mapped_column(Float, nullable=True)      # building committee / month

    # ── Physical ─────────────────────────────────────────────────────────────
    area_sqm: Mapped[float] = mapped_column(Float, nullable=True)        # total apartment area
    garden_sqm: Mapped[float] = mapped_column(Float, nullable=True)      # garden / yard
    rooms: Mapped[float] = mapped_column(Float, nullable=True)           # комнат (может быть дробным: 2.5, 3.5)
    bathrooms: Mapped[int] = mapped_column(Integer, nullable=True)
    toilets: Mapped[int] = mapped_column(Integer, nullable=True)
    floor: Mapped[int] = mapped_column(Integer, nullable=True)
    total_floors: Mapped[int] = mapped_column(Integer, nullable=True)
    year_built: Mapped[int] = mapped_column(Integer, nullable=True)
    condition: Mapped[str] = mapped_column(String, nullable=True)
    # new | renovated | good | requires_renovation

    # ── Features (boolean) ───────────────────────────────────────────────────
    has_elevator: Mapped[bool] = mapped_column(Boolean, default=False)
    has_parking: Mapped[bool] = mapped_column(Boolean, default=False)
    has_storage: Mapped[bool] = mapped_column(Boolean, default=False)    # mahsan (מחסן)
    has_mamad: Mapped[bool] = mapped_column(Boolean, default=False)      # safe room (ממ"ד)
    has_balcony: Mapped[bool] = mapped_column(Boolean, default=False)
    has_garden: Mapped[bool] = mapped_column(Boolean, default=False)
    has_ac: Mapped[bool] = mapped_column(Boolean, default=False)
    has_solar_water: Mapped[bool] = mapped_column(Boolean, default=False) # דוד שמש (солнечный бойлер)
    has_shelter_building: Mapped[bool] = mapped_column(Boolean, default=False)  # миклат в здании (מקלט)
    has_pool: Mapped[bool] = mapped_column(Boolean, default=False)
    has_bars: Mapped[bool] = mapped_column(Boolean, default=False)        # סורגים
    accessible: Mapped[bool] = mapped_column(Boolean, default=False)      # נגיש לנכים
    furniture: Mapped[str] = mapped_column(String, nullable=True)         # none | partial | full

    # ── Availability ─────────────────────────────────────────────────────────
    entry_date: Mapped[str] = mapped_column(String, nullable=True)
    # "flexible" | "immediate" | ISO date string

    # ── Listing meta ─────────────────────────────────────────────────────────
    is_exclusive: Mapped[bool] = mapped_column(Boolean, default=False)   # בבלעדיות
    is_with_broker: Mapped[bool] = mapped_column(Boolean, default=True)  # מתיווך
    guid_1c: Mapped[str] = mapped_column(String, nullable=True, unique=True, index=True)
    # GUID объекта из evERP (уникальный идентификатор)
    owner_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), nullable=True)  # владелец объекта (клиент)
    # ── Маркетинг: где публикуется объект ─────────────────────────────────────
    marketing_active: Mapped[bool] = mapped_column(Boolean, default=True)   # мастер-переключатель выгрузок
    publish_site: Mapped[bool] = mapped_column(Boolean, default=True)       # сайт (API — позже)
    publish_facebook: Mapped[bool] = mapped_column(Boolean, default=True)   # Facebook Marketplace (Home Listings)
    publish_whatsapp: Mapped[bool] = mapped_column(Boolean, default=True)   # каталог WhatsApp
    site_external_id: Mapped[str] = mapped_column(String, nullable=True, index=True)
    # uuid объекта на сайте beitfamily.co.il (выдаётся сайтом при создании через API)
    site_synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    # когда объект последний раз успешно выгружен на сайт
    # ── Контент для сайта (отдельный от внутреннего, на трёх языках) ──────────
    site_name_en: Mapped[str] = mapped_column(String, nullable=True)   # заголовок для сайта (EN)
    site_name_ru: Mapped[str] = mapped_column(String, nullable=True)   # заголовок для сайта (RU)
    site_name_he: Mapped[str] = mapped_column(String, nullable=True)   # заголовок для сайта (HE)
    site_desc_en: Mapped[str] = mapped_column(Text, nullable=True)     # описание для сайта (EN)
    site_desc_ru: Mapped[str] = mapped_column(Text, nullable=True)     # описание для сайта (RU)
    site_desc_he: Mapped[str] = mapped_column(Text, nullable=True)     # описание для сайта (HE)
    site_photos: Mapped[str] = mapped_column(Text, nullable=True)
    # выбранные для сайта фото (через запятую, первая — главная/обложка).
    # Пусто → на сайт уходят все фото объекта (photo_urls).
    # Цены для сайта в трёх валютах (на сайте три отдельных поля цены).
    site_price_usd: Mapped[int] = mapped_column(Integer, nullable=True)   # $ → price_en
    site_price_rub: Mapped[int] = mapped_column(Integer, nullable=True)   # ₽ → price_ru
    site_price_ils: Mapped[int] = mapped_column(Integer, nullable=True)   # ₪ → price_he
    site_amenities: Mapped[str] = mapped_column(Text, nullable=True)
    # выбранные удобства сайта (id через запятую из справочника /api/amenities/).
    # Пусто → авто-подбор по ключевым словам (старое поведение).
    description: Mapped[str] = mapped_column(Text, nullable=True)
    photo_urls: Mapped[str] = mapped_column(Text, nullable=True)         # comma-separated URLs

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    agent: Mapped["Agent"] = relationship(back_populates="properties")
    owner: Mapped["Client"] = relationship("Client", foreign_keys=[owner_id])
    showings: Mapped[list["Showing"]] = relationship(back_populates="property")
    photos: Mapped[list["PropertyPhoto"]] = relationship(
        back_populates="property", cascade="all, delete-orphan",
        order_by="PropertyPhoto.sort_order",
    )


# ─── PropertyPhoto (фото объекта: файл у нас или внешняя ссылка) ───────────────

class PropertyPhoto(Base):
    __tablename__ = "property_photos"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id"), nullable=False, index=True)
    path: Mapped[str] = mapped_column(String, nullable=True)   # относительный путь в media (наш файл)
    url: Mapped[str] = mapped_column(String, nullable=True)    # внешняя ссылка (старые объекты с сайта)
    is_site: Mapped[bool] = mapped_column(Boolean, default=False)   # публиковать на сайт
    is_main: Mapped[bool] = mapped_column(Boolean, default=False)   # главная/обложка
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String, default="admin")    # admin | agent | import
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    property: Mapped["Property"] = relationship(back_populates="photos")


# ─── Client ──────────────────────────────────────────────────────────────────

class Client(Base):
    __tablename__ = "clients"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), nullable=False)

    name: Mapped[str] = mapped_column(String, nullable=False)
    phone: Mapped[str] = mapped_column(String, nullable=True)            # основной телефон (звонок/WhatsApp/дедуп)
    phones_extra: Mapped[str] = mapped_column(Text, nullable=True)       # доп. телефоны, через запятую
    email: Mapped[str] = mapped_column(String, nullable=True)
    guid_1c: Mapped[str] = mapped_column(String, nullable=True, unique=True, index=True)  # Ref_Key из 1С (дедуп импорта)

    client_type: Mapped[str] = mapped_column(String, nullable=False)  # основная роль (для совместимости)
    roles: Mapped[str] = mapped_column(String, nullable=True)
    # все роли клиента через запятую: buyer, seller, renter (арендатор), landlord (арендодатель).
    # Клиент может совмещать несколько (напр. «seller,renter»). Пусто → = client_type.
    budget_max: Mapped[float] = mapped_column(Float, nullable=True)
    rooms_needed: Mapped[int] = mapped_column(Integer, nullable=True)
    city_preference: Mapped[str] = mapped_column(String, nullable=True)
    birth_date: Mapped[str] = mapped_column(String, nullable=True)     # ISO YYYY-MM-DD
    notes: Mapped[str] = mapped_column(Text, nullable=True)

    # ── WhatsApp (Green API) ──────────────────────────────────────────────────
    avatar_url: Mapped[str] = mapped_column(String, nullable=True)      # фото из WhatsApp (/media/avatars/…)
    wa_name: Mapped[str] = mapped_column(String, nullable=True)         # имя профиля в WhatsApp
    wa_checked_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    agent: Mapped["Agent"] = relationship("Agent", foreign_keys=[agent_id])
    showings: Mapped[list["Showing"]] = relationship(back_populates="client")


# ─── Showing ─────────────────────────────────────────────────────────────────

class Showing(Base):
    __tablename__ = "showings"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), nullable=False)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id"), nullable=True)   # необязателен (объект партнёра)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), nullable=False)

    scheduled_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    status: Mapped[str] = mapped_column(String, default="pending")  # pending | confirmed | done | cancelled
    notes: Mapped[str] = mapped_column(Text, nullable=True)
    is_partner_object: Mapped[bool] = mapped_column(Boolean, default=False)   # показ объекта партнёра
    partner_object: Mapped[str] = mapped_column(String, nullable=True)        # описание/адрес объекта партнёра

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    agent: Mapped["Agent"] = relationship(back_populates="showings")
    property: Mapped["Property"] = relationship(back_populates="showings")
    client: Mapped["Client"] = relationship(back_populates="showings")


# ─── Task ────────────────────────────────────────────────────────────────────

class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), nullable=False)

    title: Mapped[str] = mapped_column(String, nullable=False)
    priority: Mapped[str] = mapped_column(String, default="normal")
    # high (красная точка) | normal (синяя) | low (золотая)

    due_date: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    is_done: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, nullable=True)

    # Optional links
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), nullable=True)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id"), nullable=True)
    showing_id: Mapped[str] = mapped_column(ForeignKey("showings.id"), nullable=True)
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id"), nullable=True)
    source_ref: Mapped[str] = mapped_column(String, nullable=True, index=True)  # ключ идемпотентности авто-задач

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    agent: Mapped["Agent"] = relationship("Agent", foreign_keys=[agent_id])
    client: Mapped["Client"] = relationship("Client", foreign_keys=[client_id])
    property: Mapped["Property"] = relationship("Property", foreign_keys=[property_id])
    showing: Mapped["Showing"] = relationship("Showing", foreign_keys=[showing_id])


# ─── Lease (договор аренды) ───────────────────────────────────────────────────

class Lease(Base):
    """
    Договор аренды: связывает объект с арендодателем и арендатором,
    хранит сроки договора, ссылку на скан и статус.
    """
    __tablename__ = "leases"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), nullable=True)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id"), nullable=False)
    landlord_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), nullable=True)  # арендодатель (хозяин)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), nullable=True)    # арендатор

    rent_price: Mapped[float] = mapped_column(Float, nullable=True)          # ставка аренды / мес
    landlord_id_number: Mapped[str] = mapped_column(String, nullable=True)   # ТЗ хозяина (תעודת זהות)
    tenant_id_number: Mapped[str] = mapped_column(String, nullable=True)     # ТЗ арендатора

    contract_date: Mapped[str] = mapped_column(String, nullable=True)   # дата договора (ISO)
    move_in_date: Mapped[str] = mapped_column(String, nullable=True)    # дата вселения (ISO)
    end_date: Mapped[str] = mapped_column(String, nullable=True)        # конец договора (ISO)
    reminder_date: Mapped[str] = mapped_column(String, nullable=True)   # дата звонка / напоминания (ISO)

    contract_url: Mapped[str] = mapped_column(Text, nullable=True)      # ссылка на скан договора
    status: Mapped[str] = mapped_column(String, default="archived")     # active | expired | archived
    notes: Mapped[str] = mapped_column(Text, nullable=True)
    source_ref: Mapped[str] = mapped_column(String, nullable=True, unique=True, index=True)
    # source_ref — ключ идемпотентности импорта (напр. "nelidov:<row>")

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    property: Mapped["Property"] = relationship("Property", foreign_keys=[property_id])
    landlord: Mapped["Client"] = relationship("Client", foreign_keys=[landlord_id])
    tenant: Mapped["Client"] = relationship("Client", foreign_keys=[tenant_id])
    agent: Mapped["Agent"] = relationship("Agent", foreign_keys=[agent_id])


# ─── Setting (системные параметры, одна строка id=1) ──────────────────────────

class Setting(Base):
    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    shared_properties: Mapped[bool] = mapped_column(Boolean, default=True)   # все агенты видят все объекты
    shared_clients: Mapped[bool] = mapped_column(Boolean, default=False)     # все агенты видят всех клиентов
    birthday_reminder_days: Mapped[int] = mapped_column(Integer, default=7)  # за сколько дней напоминать о ДР

    # ── SMTP (отправка писем: восстановление пароля, уведомления) ─────────────
    smtp_host: Mapped[str] = mapped_column(String, default="")
    smtp_port: Mapped[int] = mapped_column(Integer, default=587)
    smtp_user: Mapped[str] = mapped_column(String, default="")
    smtp_password: Mapped[str] = mapped_column(String, default="")
    smtp_from: Mapped[str] = mapped_column(String, default="")           # адрес отправителя
    smtp_from_name: Mapped[str] = mapped_column(String, default="Beit CRM")
    smtp_use_tls: Mapped[bool] = mapped_column(Boolean, default=True)    # STARTTLS (порт 587)
    smtp_use_ssl: Mapped[bool] = mapped_column(Boolean, default=False)   # SSL/TLS (порт 465)

    # ── WhatsApp через Green API ──────────────────────────────────────────────
    green_api_url: Mapped[str] = mapped_column(String, default="")
    green_api_id_instance: Mapped[str] = mapped_column(String, default="")
    green_api_token: Mapped[str] = mapped_column(String, default="")     # секрет, наружу не отдаётся
    wa_default_country_code: Mapped[str] = mapped_column(String, default="972")

    # ── Пороги авто-задач по лидам ────────────────────────────────────────────
    lead_unaccepted_hours: Mapped[int] = mapped_column(Integer, default=3)    # непринятый лид — через, ч
    lead_overdue_days: Mapped[int] = mapped_column(Integer, default=2)        # просроченный лид — дней без активности
    lease_reminder_days: Mapped[int] = mapped_column(Integer, default=30)     # окончание аренды — за, дней
    showing_reminder_hours: Mapped[int] = mapped_column(Integer, default=2)   # напоминание о показе — за, ч
    event_reminder_days: Mapped[int] = mapped_column(Integer, default=1)      # напоминание о событии — за, дней


# ─── Lead (обращение) ─────────────────────────────────────────────────────────

class Lead(Base):
    """
    Обращение/лид: входящий запрос (сайт, почта, импорт из 1С и т.д.).
    Человек хранится в Client; связь интереса к объектам — в Interest.
    """
    __tablename__ = "leads"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), nullable=True)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id"), nullable=True)  # если обращение по объекту
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), nullable=True)          # ответственный

    # Контакт из обращения (на случай, если клиент ещё не заведён)
    name: Mapped[str] = mapped_column(String, nullable=True)
    phone: Mapped[str] = mapped_column(String, nullable=True)
    email: Mapped[str] = mapped_column(String, nullable=True)

    source: Mapped[str] = mapped_column(String, nullable=True)          # whatsapp|telegram|facebook|instagram|site|marketplace|yad2|call|referral|other
    deal_kind: Mapped[str] = mapped_column(String, nullable=True)       # тип лида: rent_in (снять) | rent_out (сдать) | buy (купить) | sell (продать)
    ad_campaign: Mapped[str] = mapped_column(String, nullable=True)     # рекламная кампания/объявление (Meta)
    status: Mapped[str] = mapped_column(String, default="new")          # new|accepted|in_progress|waiting|closed
    outcome: Mapped[str] = mapped_column(String, nullable=True)         # deal|client_refused|not_suitable|duplicate|no_answer
    qualification: Mapped[str] = mapped_column(String, nullable=True)   # actual|perspective|unqualified

    answers: Mapped[str] = mapped_column(Text, nullable=True)           # ответы опроса (текст/JSON)
    notes: Mapped[str] = mapped_column(Text, nullable=True)

    guid_1c: Mapped[str] = mapped_column(String, nullable=True, unique=True, index=True)   # разовая миграция из 1С
    source_ref: Mapped[str] = mapped_column(String, nullable=True, unique=True, index=True) # напр. "mail:<message-id>"

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)  # для «просрочен»

    client: Mapped["Client"] = relationship("Client", foreign_keys=[client_id])
    property: Mapped["Property"] = relationship("Property", foreign_keys=[property_id])
    agent: Mapped["Agent"] = relationship("Agent", foreign_keys=[agent_id])
    comments: Mapped[list["LeadComment"]] = relationship(
        "LeadComment", back_populates="lead", cascade="all, delete-orphan",
        order_by="LeadComment.created_at",
    )


class LeadComment(Base):
    """История общения по лиду: комментарии с автором и датой."""
    __tablename__ = "lead_comments"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id"), nullable=False)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), nullable=True)   # автор
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    lead: Mapped["Lead"] = relationship("Lead", back_populates="comments")
    agent: Mapped["Agent"] = relationship("Agent", foreign_keys=[agent_id])


# ─── Interest (интерес человека к объекту, многие-ко-многим) ──────────────────

class Interest(Base):
    """
    Связь «человек ↔ объект» со статусом. Один объект → много заинтересованных,
    один человек → много объектов.
    """
    __tablename__ = "interests"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=gen_uuid)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), nullable=False)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id"), nullable=False)
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id"), nullable=True)   # из какого обращения
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), nullable=True)

    status: Mapped[str] = mapped_column(String, default="interested")  # interested|shown|refused|deal
    notes: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    client: Mapped["Client"] = relationship("Client", foreign_keys=[client_id])
    property: Mapped["Property"] = relationship("Property", foreign_keys=[property_id])

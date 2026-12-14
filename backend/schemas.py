from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field


# ─── Token ───────────────────────────────────────────────────────────────────

class Token(BaseModel):
    access_token: str
    token_type: str


# ─── Agent ───────────────────────────────────────────────────────────────────

class AgentCreate(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None
    password: str
    company: Optional[str] = None
    role: str = "agent"
    experience_years: Optional[int] = None
    avatar_url: Optional[str] = None


class AgentOut(BaseModel):
    id: str
    name: str
    email: str
    phone: Optional[str]
    company: Optional[str]
    role: str
    experience_years: Optional[int]
    avatar_url: Optional[str]
    preferred_address_lang: Optional[str]
    preferred_lang: Optional[str] = None
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class AgentUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    role: Optional[str] = None
    experience_years: Optional[int] = None
    avatar_url: Optional[str] = None
    preferred_address_lang: Optional[str] = None  # en | ru | he
    preferred_lang: Optional[str] = None          # язык интерфейса и писем: ru | en | he
    is_active: Optional[bool] = None       # admin: activate / deactivate


class AgentAdminUpdate(AgentUpdate):
    """Админское редактирование агента: помимо AgentUpdate можно менять email."""
    email: Optional[EmailStr] = None


class ChangePassword(BaseModel):
    current_password: str
    new_password: str


class ChangeEmail(BaseModel):
    new_email: EmailStr
    current_password: str          # подтверждение личности при смене email


class ForgotPassword(BaseModel):
    email: EmailStr


class ResetPassword(BaseModel):
    token: str
    new_password: str


# ─── Property ────────────────────────────────────────────────────────────────

class PropertyCreate(BaseModel):
    # Identification
    title: str
    property_type: Optional[str] = None
    # apartment | duplex | garden_apt | penthouse | rooftop | cottage | villa | studio | commercial
    deal_type: str                          # sale | rent
    agent_id: Optional[str] = None           # set by admin when creating on behalf of agent

    
    # Location
    address: str                             # основной адрес (en)
    address_ru: Optional[str] = None         # адрес на русском
    address_he: Optional[str] = None         # адрес на иврите
    city: str
    city_ru: Optional[str] = None
    city_he: Optional[str] = None
    neighborhood: Optional[str] = None
    house_number: Optional[str] = None       # номер дома (строка, бывает «12/3»)
    apt_number: Optional[str] = None         # номер квартиры (строка, бывает «5/2»)
    latitude: Optional[float] = None
    longitude: Optional[float] = None

    # Price
    price: float
    price_currency: str = "ILS"
    arnona: Optional[float] = None          # municipal tax / month
    vaad_bayit: Optional[float] = None      # building committee fee / month

    # Physical
    area_sqm: Optional[float] = None
    garden_sqm: Optional[float] = None
    rooms: Optional[float] = None
    bathrooms: Optional[int] = None
    toilets: Optional[int] = None
    floor: Optional[int] = None
    total_floors: Optional[int] = None
    year_built: Optional[int] = None
    condition: Optional[str] = None        # new | renovated | good | requires_renovation

    # Features
    has_elevator: bool = False
    has_parking: bool = False
    has_storage: bool = False              # mahsan (מחסן)
    has_mamad: bool = False                # safe room (ממ"ד)
    has_balcony: bool = False
    has_garden: bool = False
    has_ac: bool = False
    has_solar_water: bool = False
    has_shelter_building: bool = False     # миклат в здании
    has_pool: bool = False
    has_bars: bool = False
    accessible: bool = False
    furniture: Optional[str] = None       # none | partial | full

    # Availability
    entry_date: Optional[str] = None      # "flexible" | "immediate" | ISO date

    # Listing meta
    is_exclusive: bool = False
    is_with_broker: bool = True
    guid_1c: Optional[str] = None          # GUID из evERP (уникальный идентификатор)
    owner_id: Optional[str] = None         # владелец объекта (клиент)
    # Маркетинг (где публикуется)
    marketing_active: bool = True
    publish_site: bool = True
    publish_facebook: bool = True
    publish_whatsapp: bool = True
    description: Optional[str] = None
    photo_urls: Optional[str] = None      # comma-separated URLs
    # Контент для сайта (отдельный от внутреннего, на трёх языках)
    site_name_en: Optional[str] = None
    site_name_ru: Optional[str] = None
    site_name_he: Optional[str] = None
    site_desc_en: Optional[str] = None
    site_desc_ru: Optional[str] = None
    site_desc_he: Optional[str] = None
    site_photos: Optional[str] = None     # выбранные для сайта фото (первая — главная)
    site_price_usd: Optional[int] = None
    site_price_rub: Optional[int] = None
    site_price_ils: Optional[int] = None
    site_amenities: Optional[str] = None


class PropertyUpdate(BaseModel):
    title: Optional[str] = None
    status: Optional[str] = None
    agent_id: Optional[str] = None
    deal_type: Optional[str] = None
    property_type: Optional[str] = None
    address: Optional[str] = None
    address_ru: Optional[str] = None
    address_he: Optional[str] = None
    city: Optional[str] = None
    city_ru: Optional[str] = None
    city_he: Optional[str] = None
    neighborhood: Optional[str] = None
    house_number: Optional[str] = None
    apt_number: Optional[str] = None
    price: Optional[float] = None
    arnona: Optional[float] = None
    vaad_bayit: Optional[float] = None
    rooms: Optional[float] = None
    bathrooms: Optional[int] = None
    area_sqm: Optional[float] = None
    garden_sqm: Optional[float] = None
    floor: Optional[int] = None
    total_floors: Optional[int] = None
    year_built: Optional[int] = None
    condition: Optional[str] = None
    furniture: Optional[str] = None
    entry_date: Optional[str] = None
    has_elevator: Optional[bool] = None
    has_parking: Optional[bool] = None
    has_storage: Optional[bool] = None
    has_mamad: Optional[bool] = None
    has_balcony: Optional[bool] = None
    has_garden: Optional[bool] = None
    has_ac: Optional[bool] = None
    has_solar_water: Optional[bool] = None
    has_shelter_building: Optional[bool] = None
    has_pool: Optional[bool] = None
    accessible: Optional[bool] = None
    is_exclusive: Optional[bool] = None
    is_with_broker: Optional[bool] = None
    guid_1c: Optional[str] = None
    owner_id: Optional[str] = None
    marketing_active: Optional[bool] = None
    publish_site: Optional[bool] = None
    publish_facebook: Optional[bool] = None
    publish_whatsapp: Optional[bool] = None
    description: Optional[str] = None
    photo_urls: Optional[str] = None
    site_name_en: Optional[str] = None
    site_name_ru: Optional[str] = None
    site_name_he: Optional[str] = None
    site_desc_en: Optional[str] = None
    site_desc_ru: Optional[str] = None
    site_desc_he: Optional[str] = None
    site_photos: Optional[str] = None
    site_price_usd: Optional[int] = None
    site_price_rub: Optional[int] = None
    site_price_ils: Optional[int] = None
    site_amenities: Optional[str] = None


class PropertyOut(PropertyCreate):
    id: str
    agent_id: str
    status: str
    price_per_sqm: Optional[float] = None   # computed: price / area_sqm
    site_external_id: Optional[str] = None  # uuid на сайте (если выгружен)
    site_synced_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    # Ответственный агент по объекту (заполняется в детальном эндпоинте)
    agent_name: Optional[str] = None
    agent_phone: Optional[str] = None
    agent_company: Optional[str] = None
    # Владелец объекта (клиент) — заполняется в админских эндпоинтах
    owner_name: Optional[str] = None
    owner_phone: Optional[str] = None
    # Фото объекта — заполняется ЯВНО в _prop_out. validation_alias на несуществующий
    # атрибут не даёт pydantic тянуть сырые ORM-строки PropertyPhoto (там url=None).
    photos: list["PhotoOut"] = Field(default_factory=list, validation_alias="__photos__")

    model_config = {"from_attributes": True}


class PhotoOut(BaseModel):
    id: str
    url: str                 # публичный URL (наш файл в /media или внешняя ссылка)
    is_site: bool = False    # публикуется на сайт
    is_main: bool = False    # главная/обложка
    sort_order: int = 0
    source: str = "admin"    # admin | agent | import


class PhotoPatch(BaseModel):
    is_site: Optional[bool] = None
    is_main: Optional[bool] = None
    sort_order: Optional[int] = None


PropertyOut.model_rebuild()   # резолв forward-ref "PhotoOut"


# ─── Client ──────────────────────────────────────────────────────────────────

class ClientCreate(BaseModel):
    name: str
    phone: Optional[str] = None
    phones_extra: Optional[str] = None
    email: Optional[str] = None
    client_type: str                 # основная роль
    roles: Optional[str] = None       # все роли через запятую
    budget_max: Optional[float] = None
    rooms_needed: Optional[int] = None
    city_preference: Optional[str] = None
    birth_date: Optional[str] = None       # ISO YYYY-MM-DD
    notes: Optional[str] = None


class ClientUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    phones_extra: Optional[str] = None
    email: Optional[str] = None
    client_type: Optional[str] = None       # основная роль
    roles: Optional[str] = None
    budget_max: Optional[float] = None
    rooms_needed: Optional[int] = None
    city_preference: Optional[str] = None
    birth_date: Optional[str] = None
    notes: Optional[str] = None


class ClientAdminCreate(ClientCreate):
    agent_id: Optional[str] = None         # админ может назначить владельца-агента


class ClientAdminUpdate(ClientUpdate):
    agent_id: Optional[str] = None


class ClientOut(ClientCreate):
    id: str
    agent_id: str
    agent_name: Optional[str] = None       # владелец-агент (для отображения/фильтра админом)
    avatar_url: Optional[str] = None       # фото из WhatsApp (/media/avatars/…)
    wa_name: Optional[str] = None          # имя, найденное в WhatsApp
    wa_checked_at: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}


# ─── WhatsApp (Green API) ─────────────────────────────────────────────────────

class WhatsAppSettingsOut(BaseModel):
    green_api_url: str
    green_api_id_instance: str
    wa_default_country_code: str
    green_api_token_set: bool = False      # токен не возвращается, только факт наличия
    configured: bool = False


class WhatsAppSettingsUpdate(BaseModel):
    green_api_url: Optional[str] = None
    green_api_id_instance: Optional[str] = None
    green_api_token: Optional[str] = None   # пусто/None — токен не меняется
    wa_default_country_code: Optional[str] = None


class WhatsAppTestOut(BaseModel):
    state: str
    authorized: bool


class WhatsAppRefreshOut(BaseModel):
    """Результат кнопки «Обновить из WhatsApp»."""
    exists: bool
    wa_name: Optional[str] = None
    name_updated: bool = False
    avatar_updated: bool = False
    avatar_hidden: bool = False
    client: ClientOut


class BroadcastResultItem(BaseModel):
    client_id: str
    name: str
    phone: Optional[str] = None
    ok: bool
    error: Optional[str] = None


class BroadcastOut(BaseModel):
    total: int
    sent: int
    failed: int
    skipped: int
    results: list[BroadcastResultItem]


# ─── Lease (договор аренды) ───────────────────────────────────────────────────

class LeaseCreate(BaseModel):
    property_id: str
    landlord_id: Optional[str] = None
    tenant_id: Optional[str] = None
    rent_price: Optional[float] = None
    landlord_id_number: Optional[str] = None
    tenant_id_number: Optional[str] = None
    contract_date: Optional[str] = None
    move_in_date: Optional[str] = None
    end_date: Optional[str] = None
    reminder_date: Optional[str] = None
    contract_url: Optional[str] = None
    status: str = "archived"                # active | expired | archived
    notes: Optional[str] = None
    source_ref: Optional[str] = None


class LeaseUpdate(BaseModel):
    property_id: Optional[str] = None
    landlord_id: Optional[str] = None
    tenant_id: Optional[str] = None
    rent_price: Optional[float] = None
    landlord_id_number: Optional[str] = None
    tenant_id_number: Optional[str] = None
    contract_date: Optional[str] = None
    move_in_date: Optional[str] = None
    end_date: Optional[str] = None
    reminder_date: Optional[str] = None
    contract_url: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None


class LeaseOut(LeaseCreate):
    id: str
    agent_id: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class LeaseView(LeaseOut):
    """LeaseOut + join-поля для отображения (адрес объекта, имена сторон)."""
    property_address: Optional[str] = None
    property_city: Optional[str] = None
    property_city_ru: Optional[str] = None
    property_city_he: Optional[str] = None
    landlord_name: Optional[str] = None
    landlord_phone: Optional[str] = None
    tenant_name: Optional[str] = None
    tenant_phone: Optional[str] = None


# ─── Showing ─────────────────────────────────────────────────────────────────

class ShowingCreate(BaseModel):
    property_id: Optional[str] = None       # необязателен (показ объекта партнёра)
    client_id: str
    scheduled_at: datetime
    notes: Optional[str] = None
    is_partner_object: bool = False
    partner_object: Optional[str] = None


class ShowingUpdate(BaseModel):
    status: Optional[str] = None     # pending | confirmed | done | cancelled
    scheduled_at: Optional[datetime] = None
    notes: Optional[str] = None
    property_id: Optional[str] = None
    is_partner_object: Optional[bool] = None
    partner_object: Optional[str] = None


class ShowingOut(BaseModel):
    id: str
    agent_id: str
    property_id: Optional[str] = None
    client_id: str
    scheduled_at: datetime
    status: str
    notes: Optional[str]
    created_at: datetime
    is_partner_object: bool = False
    partner_object: Optional[str] = None
    # Property summary
    property_title: Optional[str] = None
    property_address: Optional[str] = None       # EN
    property_address_ru: Optional[str] = None
    property_address_he: Optional[str] = None
    property_city: Optional[str] = None
    property_city_ru: Optional[str] = None
    property_city_he: Optional[str] = None
    property_rooms: Optional[int] = None
    property_area_sqm: Optional[float] = None
    property_price: Optional[float] = None
    property_deal_type: Optional[str] = None
    # Client summary
    client_name: Optional[str] = None
    client_phone: Optional[str] = None

    model_config = {"from_attributes": True}


# ─── Stats ───────────────────────────────────────────────────────────────────

class AgentStats(BaseModel):
    total_properties: int
    active_properties: int
    total_clients: int
    showings_this_month: int
    deals_this_month: int
    career_deals: int                # all-time showings with status "done"


# ─── Task ────────────────────────────────────────────────────────────────────

class TaskCreate(BaseModel):
    title: str
    priority: str = "normal"          # high | normal | low
    due_date: Optional[datetime] = None
    notes: Optional[str] = None
    client_id: Optional[str] = None
    property_id: Optional[str] = None
    showing_id: Optional[str] = None


class TaskUpdate(BaseModel):
    title: Optional[str] = None
    priority: Optional[str] = None
    due_date: Optional[datetime] = None
    is_done: Optional[bool] = None
    notes: Optional[str] = None
    client_id: Optional[str] = None
    property_id: Optional[str] = None
    showing_id: Optional[str] = None


class TaskOut(BaseModel):
    id: str
    agent_id: str
    title: str
    priority: str
    due_date: Optional[datetime]
    is_done: bool
    notes: Optional[str]
    # linked entity summaries
    client_id: Optional[str]
    client_name: Optional[str] = None
    property_id: Optional[str]
    property_address: Optional[str] = None
    showing_id: Optional[str]
    created_at: datetime
    is_birthday: bool = False               # виртуальная задача-напоминание о ДР
    birthday_kind: Optional[str] = None     # "birthday" | "prep"

    model_config = {"from_attributes": True}


# ─── Settings (системные параметры) ───────────────────────────────────────────

class SettingsOut(BaseModel):
    shared_properties: bool
    shared_clients: bool
    birthday_reminder_days: int
    lead_unaccepted_hours: int = 3
    lead_overdue_days: int = 2
    lease_reminder_days: int = 30
    showing_reminder_hours: int = 2
    event_reminder_days: int = 1

    model_config = {"from_attributes": True}


class SettingsUpdate(BaseModel):
    shared_properties: Optional[bool] = None
    shared_clients: Optional[bool] = None
    birthday_reminder_days: Optional[int] = None
    lead_unaccepted_hours: Optional[int] = None
    lead_overdue_days: Optional[int] = None
    lease_reminder_days: Optional[int] = None
    showing_reminder_hours: Optional[int] = None
    event_reminder_days: Optional[int] = None


# ─── SMTP settings (админ) ────────────────────────────────────────────────────

class SmtpSettingsOut(BaseModel):
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_from: str
    smtp_from_name: str
    smtp_use_tls: bool
    smtp_use_ssl: bool
    smtp_password_set: bool = False        # пароль не возвращается, только факт наличия

    model_config = {"from_attributes": True}


class SmtpSettingsUpdate(BaseModel):
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_user: Optional[str] = None
    # Пустая строка/None — пароль не меняется; непустая строка — новый пароль
    smtp_password: Optional[str] = None
    smtp_from: Optional[EmailStr] = None
    smtp_from_name: Optional[str] = None
    smtp_use_tls: Optional[bool] = None
    smtp_use_ssl: Optional[bool] = None


class SmtpTestRequest(BaseModel):
    to: EmailStr                            # адрес для тестового письма


# ─── Lead (обращение) ─────────────────────────────────────────────────────────

class LeadCreate(BaseModel):
    client_id: Optional[str] = None
    property_id: Optional[str] = None
    agent_id: Optional[str] = None
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    source: Optional[str] = None
    deal_kind: Optional[str] = None
    ad_campaign: Optional[str] = None
    status: str = "new"
    qualification: Optional[str] = None
    answers: Optional[str] = None
    notes: Optional[str] = None


class LeadUpdate(BaseModel):
    client_id: Optional[str] = None
    property_id: Optional[str] = None
    agent_id: Optional[str] = None
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    source: Optional[str] = None
    deal_kind: Optional[str] = None
    ad_campaign: Optional[str] = None
    status: Optional[str] = None
    outcome: Optional[str] = None
    qualification: Optional[str] = None
    answers: Optional[str] = None
    notes: Optional[str] = None


class LeadCommentOut(BaseModel):
    id: str
    text: str
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class LeadCommentCreate(BaseModel):
    text: str


class LeadOut(BaseModel):
    id: str
    client_id: Optional[str] = None
    property_id: Optional[str] = None
    agent_id: Optional[str] = None
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    source: Optional[str] = None
    deal_kind: Optional[str] = None
    ad_campaign: Optional[str] = None
    status: str
    outcome: Optional[str] = None
    qualification: Optional[str] = None
    answers: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime
    last_activity_at: Optional[datetime] = None
    # join-поля для отображения
    client_name: Optional[str] = None
    agent_name: Optional[str] = None
    property_address: Optional[str] = None

    model_config = {"from_attributes": True}


class LeadDetail(LeadOut):
    comments: list[LeadCommentOut] = []


class LeadSummary(BaseModel):
    total: int
    new: int
    unaccepted: int   # new дольше порога
    overdue: int      # в работе без активности дольше порога


# ─── Interest (интерес человека к объекту) ────────────────────────────────────

class InterestCreate(BaseModel):
    client_id: str
    property_id: str
    lead_id: Optional[str] = None
    status: str = "interested"
    notes: Optional[str] = None


class InterestUpdate(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None


class InterestOut(BaseModel):
    id: str
    client_id: str
    property_id: str
    lead_id: Optional[str] = None
    agent_id: Optional[str] = None
    status: str
    notes: Optional[str] = None
    created_at: datetime
    # join-поля
    client_name: Optional[str] = None
    client_phone: Optional[str] = None
    property_address: Optional[str] = None

    model_config = {"from_attributes": True}

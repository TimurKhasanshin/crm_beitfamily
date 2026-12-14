from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_name: str = "Beit Agent API"
    database_url: str = "sqlite:///./beit_agent.db"
    secret_key: str = "change-me-in-production-use-openssl-rand-hex-32"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24 * 7  # 7 days

    # ── Password reset ───────────────────────────────────────────────────────
    # Базовый публичный адрес приложения (для ссылки восстановления пароля).
    # Пусто — адрес определяется автоматически из входящего запроса (домен,
    # на котором открыто приложение). Задайте явно, только если нужно
    # переопределить (например, за нестандартным прокси).
    frontend_base_url: str = ""
    reset_token_expire_minutes: int = 60          # срок жизни ссылки сброса

    # ── SMTP (отправка писем) ────────────────────────────────────────────────
    # Если smtp_host не задан — письма не отправляются, ссылка пишется в лог
    # (удобно для локальной разработки).
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@digitalev.cloud"
    smtp_from_name: str = "Beit CRM"
    smtp_use_tls: bool = True          # STARTTLS (порт 587)
    smtp_use_ssl: bool = False         # SSL/TLS (порт 465)

    # ── WhatsApp через Green API (обогащение контактов, рассылки) ─────────────
    # Параметры задаёт администратор в «Настройках»; пустые — берутся отсюда/.env.
    green_api_url: str = "https://api.green-api.com"   # apiUrl из личного кабинета
    green_api_id_instance: str = ""
    green_api_token: str = ""
    default_phone_country_code: str = "972"            # для номеров вида 050-…

    # ── Импорт из 1С EvErp (OData) — используется скриптом import_1c.py ───────
    # Логин и пароль НЕ хранить в коде — задавать в .env (ODATA_USER/ODATA_PASS).
    odata_url: str = "https://98.71.199.223/unf/odata/standard.odata"
    odata_user: str = ""
    odata_pass: str = ""

    # ── Приём заявок с сайта по почте (скрипт import_mail_leads.py) ───────────
    imap_host: str = "mail.beitfamily.co.il"
    imap_port: int = 993
    imap_ssl: bool = True
    imap_user: str = ""      # info@beitfamily.co.il — задать в .env
    imap_pass: str = ""      # пароль ящика — только в .env
    imap_folder: str = "INBOX"
    lead_mail_from: str = "info@beitfamily.co.il"     # отправитель заявок
    lead_mail_subject: str = "Новая заявка"           # тема заявок

    # ── Выгрузка объектов на сайт beitfamily.co.il (скрипт push_to_site.py) ───
    # Сайт: Django REST + JWT. Токен получаем через POST {site_api_base}/token/
    # с логином/паролем администратора сайта. Учётка — только в .env.
    site_api_base: str = "https://www.beitfamily.co.il/api"
    site_api_user: str = ""   # логин администратора сайта — задать в .env
    site_api_pass: str = ""   # пароль — только в .env
    # Публичный адрес сайта (для ссылки на карточку объекта): /realty/<uuid>/
    site_public_base: str = "https://www.beitfamily.co.il"
    # Валюта по умолчанию для поля currency на сайте, если не удалось сопоставить.
    site_default_currency_code: str = "ILS"

    # ── Хранение фото объектов (файлы у нас) ─────────────────────────────────
    # Абсолютный базовый URL CRM — чтобы фидам/сайту отдавать абсолютные ссылки
    # на наши файлы (/media/...). Если пусто — берётся это значение.
    media_base_url: str = "https://crm.beitfamily.co.il"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()

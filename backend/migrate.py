"""
migrate.py — лёгкие миграции схемы для существующей SQLite-базы.

create_all() создаёт только новые таблицы, но НЕ добавляет новые колонки к уже
существующим. Этот скрипт безопасно добавляет недостающие колонки (idempotent).

Запуск (из папки backend, с активированным venv):
    python migrate.py
"""
from sqlalchemy import text

from database import Base, engine
import models  # noqa: F401  — регистрирует все таблицы в Base.metadata для create_all

# Таблица → {колонка: SQL-тип}
MIGRATIONS = {
    "clients": {
        "roles": "VARCHAR",
        "birth_date": "VARCHAR",
        "guid_1c": "VARCHAR",
        "phones_extra": "VARCHAR",
        "avatar_url": "VARCHAR",
        "wa_name": "VARCHAR",
        "wa_checked_at": "DATETIME",
    },
    "tasks": {
        "lead_id": "VARCHAR",
        "source_ref": "VARCHAR",
    },
    "leads": {
        "deal_kind": "VARCHAR",
    },
    "showings": {
        "is_partner_object": "BOOLEAN DEFAULT 0",
        "partner_object": "VARCHAR",
    },
    "properties": {
        "house_number": "VARCHAR",
        "apt_number": "VARCHAR",
        "has_shelter_building": "BOOLEAN DEFAULT 0",
        "owner_id": "VARCHAR",
        "marketing_active": "BOOLEAN DEFAULT 1",
        "publish_site": "BOOLEAN DEFAULT 1",
        "publish_facebook": "BOOLEAN DEFAULT 1",
        "publish_whatsapp": "BOOLEAN DEFAULT 1",
        "site_external_id": "VARCHAR",
        "site_synced_at": "DATETIME",
        "site_name_en": "VARCHAR",
        "site_name_ru": "VARCHAR",
        "site_name_he": "VARCHAR",
        "site_desc_en": "TEXT",
        "site_desc_ru": "TEXT",
        "site_desc_he": "TEXT",
        "site_photos": "TEXT",
        "site_price_usd": "INTEGER",
        "site_price_rub": "INTEGER",
        "site_price_ils": "INTEGER",
        "site_amenities": "TEXT",
    },
    "agents": {
        "preferred_lang": "VARCHAR DEFAULT 'ru'",
    },
    "settings": {
        "smtp_host": "VARCHAR DEFAULT ''",
        "smtp_port": "INTEGER DEFAULT 587",
        "smtp_user": "VARCHAR DEFAULT ''",
        "smtp_password": "VARCHAR DEFAULT ''",
        "smtp_from": "VARCHAR DEFAULT ''",
        "smtp_from_name": "VARCHAR DEFAULT 'Beit CRM'",
        "smtp_use_tls": "BOOLEAN DEFAULT 1",
        "smtp_use_ssl": "BOOLEAN DEFAULT 0",
        "green_api_url": "VARCHAR DEFAULT ''",
        "green_api_id_instance": "VARCHAR DEFAULT ''",
        "green_api_token": "VARCHAR DEFAULT ''",
        "wa_default_country_code": "VARCHAR DEFAULT '972'",
        "lead_unaccepted_hours": "INTEGER DEFAULT 3",
        "lead_overdue_days": "INTEGER DEFAULT 2",
        "lease_reminder_days": "INTEGER DEFAULT 30",
        "showing_reminder_hours": "INTEGER DEFAULT 2",
        "event_reminder_days": "INTEGER DEFAULT 1",
    },
}


def existing_columns(conn, table: str) -> set:
    rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    return {r[1] for r in rows}


def _showings_property_notnull(conn) -> bool:
    """True, если showings.property_id ещё объявлен NOT NULL (старая схема)."""
    rows = conn.execute(text("PRAGMA table_info(showings)")).fetchall()
    for r in rows:  # (cid, name, type, notnull, dflt, pk)
        if r[1] == "property_id":
            return bool(r[3])
    return False


def _rebuild_showings_nullable(conn):
    """
    Пересобирает таблицу showings, делая property_id NULLABLE и добавляя
    колонки объекта партнёра. Нужно, т.к. SQLite не умеет снимать NOT NULL
    через ALTER. Данные сохраняются.
    """
    have = existing_columns(conn, "showings")
    if not have:
        return  # таблицы нет — create_all уже создал правильную
    if not _showings_property_notnull(conn):
        return  # уже nullable — ничего не делаем
    print("♻️  Пересборка showings (property_id → nullable, +партнёр)…")
    conn.execute(text("PRAGMA foreign_keys=OFF"))
    conn.execute(text("DROP TABLE IF EXISTS showings__new"))
    conn.execute(text("""
        CREATE TABLE showings__new (
            id VARCHAR PRIMARY KEY,
            agent_id VARCHAR NOT NULL REFERENCES agents(id),
            property_id VARCHAR REFERENCES properties(id),
            client_id VARCHAR NOT NULL REFERENCES clients(id),
            scheduled_at DATETIME NOT NULL,
            status VARCHAR,
            notes TEXT,
            is_partner_object BOOLEAN DEFAULT 0,
            partner_object VARCHAR,
            created_at DATETIME
        )
    """))
    conn.execute(text("""
        INSERT INTO showings__new
            (id, agent_id, property_id, client_id, scheduled_at, status, notes, created_at)
        SELECT id, agent_id, property_id, client_id, scheduled_at, status, notes, created_at
        FROM showings
    """))
    conn.execute(text("DROP TABLE showings"))
    conn.execute(text("ALTER TABLE showings__new RENAME TO showings"))
    conn.execute(text("PRAGMA foreign_keys=ON"))
    print("   showings пересобрана.")


def main():
    # На случай отсутствия новых таблиц (leases и т.п.)
    Base.metadata.create_all(bind=engine)

    with engine.begin() as conn:
        _rebuild_showings_nullable(conn)

    added = 0
    with engine.begin() as conn:
        for table, cols in MIGRATIONS.items():
            have = existing_columns(conn, table)
            if not have:
                # таблицы нет — create_all создаст её уже с нужными колонками
                continue
            for col, coltype in cols.items():
                if col not in have:
                    conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {col} {coltype}'))
                    print(f"➕  {table}.{col} ({coltype}) добавлена")
                    added += 1
    print(f"✅ Миграция завершена. Добавлено колонок: {added}")


if __name__ == "__main__":
    main()

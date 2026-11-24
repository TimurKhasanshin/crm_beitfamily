#!/usr/bin/env python3
"""
import_1c.py — Импорт объектов недвижимости из 1С EvErp OData → Beit CRM

Запуск:
    python import_1c.py

Переменные окружения (или вписать прямо здесь):
    ODATA_URL   — базовый URL OData
    ODATA_USER  — логин
    ODATA_PASS  — пароль
"""

import os
import base64
import json
import requests
import urllib3
from sqlalchemy.orm import Session
from database import engine
from models import Property

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ── CONFIG ────────────────────────────────────────────────────────────────────
# Параметры подключения берутся из переменных окружения / .env
# (ODATA_URL, ODATA_USER, ODATA_PASS) через настройки приложения.
# Логин и пароль НЕ хранятся в коде.
from config import settings

ODATA_BASE  = settings.odata_url
ODATA_USER  = settings.odata_user
ODATA_PASS  = settings.odata_pass

if not ODATA_USER or not ODATA_PASS:
    raise SystemExit(
        "Не заданы учётные данные OData. Укажите ODATA_USER и ODATA_PASS "
        "в файле backend/.env (см. .env.example) и запустите скрипт снова."
    )

CATALOG_PROPS  = f"{ODATA_BASE}/Catalog_%D0%A1%D0%97%D0%9D_%D0%9E%D0%B1%D1%8A%D0%B5%D0%BA%D1%82%D1%8B%D0%9D%D0%B5%D0%B4%D0%B2%D0%B8%D0%B6%D0%B8%D0%BC%D0%BE%D1%81%D1%82%D0%B8"
CATALOG_CITY   = f"{ODATA_BASE}/Catalog_%D0%A1%D0%97%D0%9D_%D0%93%D0%BE%D1%80%D0%BE%D0%B4%D0%B0"

def auth_header():
    creds = base64.b64encode(f"{ODATA_USER}:{ODATA_PASS}".encode()).decode()
    return {"Authorization": f"Basic {creds}"}

def odata_get(url: str, params: dict = None) -> dict:
    r = requests.get(
        url,
        headers={**auth_header(), "Accept": "application/json"},
        params=params,
        verify=False,
        timeout=30,
    )
    r.raise_for_status()
    return r.json()

# ── CITY CACHE (Город_Key → русское название) ────────────────────────────────
_city_cache: dict[str, str] = {}

def get_city_ru(city_key: str) -> str | None:
    if not city_key or city_key == "00000000-0000-0000-0000-000000000000":
        return None
    if city_key in _city_cache:
        return _city_cache[city_key]
    try:
        url = f"{CATALOG_CITY}(guid'{city_key}')"
        data = odata_get(url, {"$format": "json", "$select": "Description"})
        name = data.get("Description")
        _city_cache[city_key] = name
        return name
    except Exception as e:
        print(f"  ⚠ Не удалось получить город {city_key}: {e}")
        return None

# ── FIELD MAPPERS ─────────────────────────────────────────────────────────────
def map_furniture(val: str | None) -> str | None:
    if not val:
        return None
    v = val.lower()
    if "без" in v or "нет" in v:
        return "none"
    if "частич" in v:
        return "partial"
    if "есть" in v or "мебель" in v:
        return "full"
    return None

def map_condition(renovated: bool) -> str:
    return "renovated" if renovated else "good"

def map_record(rec: dict, city_ru: str | None) -> dict | None:
    """Map one 1C record → Property fields dict. Returns None to skip."""
    # Skip deleted or empty records
    if rec.get("DeletionMark"):
        return None
    if not rec.get("Ref_Key"):
        return None
    # Skip completely empty records (no address at all)
    if not rec.get("АдресАнгл") and not rec.get("Адрес") and not rec.get("АдресИврит"):
        return None

    # Basic fields
    address_ru = rec.get("Адрес") or ""
    address_en = rec.get("АдресАнгл") or ""
    address_he = rec.get("АдресИврит") or ""

    # Use АдресАнгл as canonical address (EN)
    # Fall back to Адрес if no EN address
    address = address_en or address_ru or "—"

    city_en = rec.get("ГородАнгл") or ""
    city_he = rec.get("ГородИврит") or ""

    rooms    = rec.get("Комнат")
    floor    = rec.get("Этаже")
    floors   = rec.get("ВсегоЭтажей")
    price    = rec.get("Цена") or 0
    arnona   = rec.get("Арнона") or 0
    vaad     = rec.get("ВаадБайт") or 0

    # Description: combine owner notes + comment
    notes = " | ".join(filter(None, [
        rec.get("ОсобенныеПожеланияХозяина", "").strip(),
        rec.get("Комментарий", "").strip(),
    ])) or None

    return {
        "guid_1c":      rec["Ref_Key"],
        # Временное поле (не колонка Property): guid владельца-контрагента из 1С.
        # Резолвится в owner_id в run_import по Client.guid_1c.
        "_owner_guid":  rec.get("ВладелецНедвижимости_Key") or None,
        "agent_id":     None,  # will be set in run_import
        "title":        rec.get("Description") or address,
        "deal_type":    "rent",
        "status":       "active",
        "property_type":"apartment",
        # Addresses
        "address":      address,
        "address_ru":   address_ru or None,
        "address_he":   address_he or None,
        # Cities
        "city":         city_en or "—",
        "city_ru":      city_ru or None,
        "city_he":      city_he or None,
        # Numeric (комнаты — дробные: 2,5 → 2.5)
        "rooms":        (lambda v: (float(str(v).replace(",", ".")) if str(v).strip() not in ("", "0", "None") else None))(rooms) if rooms is not None else None,
        "floor":        int(floor)   if floor   else None,
        "total_floors": int(floors)  if floors  else None,
        "price":        float(price) if price else 0.0,  # 0 if not set in 1C
        "arnona":       float(arnona) if arnona else None,
        "vaad_bayit":   float(vaad)  if vaad    else None,
        # Booleans
        "has_elevator": bool(rec.get("Лифт")),
        "has_parking":  bool(rec.get("ПарковочноеМесто")),
        "has_storage":  bool(rec.get("Махсан")),
        "has_mamad":    bool(rec.get("Мамад")),
        "has_balcony":  bool(rec.get("Балкон")),
        "accessible":   bool(rec.get("ПодходитДляИнвалидов")),
        # Condition & furniture
        "condition":    map_condition(bool(rec.get("Ремонт"))),
        "furniture":    map_furniture(rec.get("Мебель")),
        # Description
        "description":  notes,
        # Skip photos
        "photo_urls":   None,
    }

# ── MAIN IMPORT ───────────────────────────────────────────────────────────────
def run_import():
    print("📥 Загрузка каталога из 1С EvErp OData...")

    # Get default agent_id from DB (admin or first agent)
    with Session(engine) as db:
        from models import Agent
        agent = (
            db.query(Agent).filter_by(role="admin").first()
            or db.query(Agent).first()
        )
        if not agent:
            print("❌ В базе нет ни одного агента. Сначала запустите seed.py")
            return
        default_agent_id = agent.id
        print(f"   Агент по умолчанию: {agent.name} ({agent.email})")

    # Fetch all pages
    all_records = []
    url = CATALOG_PROPS
    params = {
        "$format": "json",
        "$top":    1000,
        "$skip":   0,
    }
    while True:
        data   = odata_get(url, params)
        batch  = data.get("value", [])
        all_records.extend(batch)
        print(f"  Получено: {len(all_records)} записей...")
        if len(batch) < params["$top"]:
            break
        params["$skip"] += params["$top"]

    print(f"\n✅ Всего записей из 1С: {len(all_records)}")

    created = updated = skipped = owners_set = 0

    with Session(engine) as db:
        from models import Client
        # Индекс контрагентов по guid для резолва владельца объекта
        client_by_guid = {
            c.guid_1c: c.id for c in
            db.query(Client).filter(Client.guid_1c.isnot(None)).all()
        }

        for rec in all_records:
            # Skip blank records
            if not rec.get("Ref_Key"):
                skipped += 1
                continue

            # Get Russian city name via navigation
            city_key = rec.get("Город_Key", "")
            city_ru  = get_city_ru(city_key)

            fields = map_record(rec, city_ru)
            if fields is None:
                skipped += 1
                continue

            # Владелец объекта: guid контрагента → owner_id (наш Client.id)
            owner_guid = fields.pop("_owner_guid", None)
            owner_id = client_by_guid.get(owner_guid) if owner_guid else None
            fields["owner_id"] = owner_id
            if owner_id:
                owners_set += 1

            guid = fields["guid_1c"]
            existing = db.query(Property).filter_by(guid_1c=guid).first()

            if existing:
                # Update
                for k, v in fields.items():
                    if k in ("guid_1c", "agent_id"):
                        continue
                    if k == "owner_id" and v is None:
                        continue   # не затираем ранее проставленного владельца
                    setattr(existing, k, v)
                updated += 1
                print(f"  ↻ Обновлён: {fields['title']}")
            else:
                # Create
                fields["agent_id"] = default_agent_id
                prop = Property(**fields)
                db.add(prop)
                created += 1
                print(f"  ✚ Создан:   {fields['title']}")

        db.commit()

    print(f"""
═══════════════════════════════════════════
  Импорт завершён
  ✚ Создано:    {created}
  ↻ Обновлено:  {updated}
  ⊘ Пропущено:  {skipped}
  👤 Владелец проставлен: {owners_set}
═══════════════════════════════════════════
""")

if __name__ == "__main__":
    run_import()

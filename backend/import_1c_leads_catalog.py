#!/usr/bin/env python3
"""
import_1c_leads_catalog.py — РАЗОВАЯ миграция лидов из 1С EvErp (Catalog_Лиды) → leads.

После переноса интеграцию с 1С по лидам отключаем (на крон НЕ ставить).
Дедуп по Ref_Key (leads.guid_1c) — повторный запуск безопасен (обновит, не задвоит).

Сопоставление полей:
  Ref_Key                       → guid_1c
  Description / НаименованиеКомпании → name
  НомерТелефонаДляПоиска         → phone  (и привязка/создание Client)
  АдресЭПДляПоиска               → email
  ИсточникПривлечения            → source (нормализовано, оригинал в notes)
  СостояниеЛида                  → status (историческое; оригинал в notes)
  ВариантЗавершения              → outcome
  СЗН_ОбъектНедвижимости_Key      → property_id (через Property.guid_1c)
  Комментарий/ОсновныеСведения/ЗаметкиЗавершенияРаботы → notes
  ДатаСоздания                   → created_at
  Ответственный                  → Администратор (Елена), по решению заказчика

Запуск (из backend, venv активен, ОДИН раз):  python import_1c_leads_catalog.py
"""
from __future__ import annotations

import base64
import re
from datetime import datetime

import requests
import urllib3
from urllib.parse import quote
from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Agent, Client, Lead, Property

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

if not settings.odata_user or not settings.odata_pass:
    raise SystemExit("Не заданы ODATA_USER / ODATA_PASS в backend/.env")

CATALOG = f"{settings.odata_url}/{quote('Catalog_Лиды')}"
PAGE = 1000
# Имена навигационных свойств для $expand передаём «как есть» —
# requests сам закодирует их один раз (иначе получается двойное кодирование → 400).
# ВариантЗавершения — перечисление (enum), его $expand не поддерживает; читаем как поле.
EXPAND = "СостояниеЛида,ИсточникПривлечения"

# Нормализация источника 1С → наш справочник source
SOURCE_MAP = {
    "сайт": "site", "site": "site",
    "yad2": "yad2", "яд2": "yad2",
    "звонок": "call", "телефон": "call", "call": "call",
    "рекоменд": "referral", "сарафан": "referral",
    "whatsapp": "whatsapp", "вотсап": "whatsapp", "ватсап": "whatsapp",
    "telegram": "telegram", "телеграм": "telegram",
    "facebook": "facebook", "фейсбук": "facebook",
    "instagram": "instagram", "инстаграм": "instagram",
    "маркетплейс": "marketplace",
}


def _auth():
    creds = base64.b64encode(f"{settings.odata_user}:{settings.odata_pass}".encode()).decode()
    return {"Authorization": f"Basic {creds}", "Accept": "application/json"}


def odata_get(params: dict) -> dict:
    r = requests.get(CATALOG, headers=_auth(), params=params, verify=False, timeout=120)
    r.raise_for_status()
    return r.json()


def _created(v):
    if not v:
        return None
    s = str(v)
    if s.startswith("0001"):
        return None
    try:
        return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def _nested_desc(rec: dict, nav: str) -> str:
    obj = rec.get(nav)
    if isinstance(obj, dict):
        return (obj.get("Description") or "").strip()
    if isinstance(obj, str):            # enum/значение приходит строкой
        return obj.strip()
    return ""


def _map_source(raw: str) -> str:
    low = (raw or "").lower()
    for key, val in SOURCE_MAP.items():
        if key in low:
            return val
    return "other"


def _map_status(state: str) -> str:
    low = (state or "").lower()
    if re.search(r"заверш|закры|успеш|отказ|сдел", low):
        return "closed"
    if re.search(r"ожид", low):
        return "waiting"
    if re.search(r"работ|процесс", low):
        return "in_progress"
    if re.search(r"прин", low):
        return "accepted"
    return "new"


def _norm_phone(p: str) -> str:
    return re.sub(r"\D", "", p or "")


def run_import():
    print("📥 РАЗОВАЯ миграция лидов из 1С (Catalog_Лиды)…")
    records, skip = [], 0
    while True:
        batch = odata_get({
            "$format": "json", "$expand": EXPAND, "$top": PAGE, "$skip": skip,
        }).get("value", [])
        records.extend(batch)
        print(f"  Получено: {len(records)}…")
        if len(batch) < PAGE:
            break
        skip += PAGE
    print(f"✅ Всего лидов из 1С: {len(records)}")

    created = updated = skipped = 0
    with Session(engine) as db:
        admin = (db.query(Agent).filter(Agent.role == "admin").first()
                 or db.query(Agent).first())
        if not admin:
            raise SystemExit("Нет администратора в базе.")

        # индекс объектов по guid_1c
        prop_by_guid = {p.guid_1c: p.id for p in
                        db.query(Property).filter(Property.guid_1c.isnot(None)).all()}

        for rec in records:
            ref = rec.get("Ref_Key")
            if not ref or rec.get("DeletionMark"):
                skipped += 1
                continue

            name = ((rec.get("Description") or rec.get("НаименованиеКомпании") or "")
                    .strip() or "Лид из 1С")
            phone = (rec.get("НомерТелефонаДляПоиска") or "").strip() or None
            email = (rec.get("АдресЭПДляПоиска") or "").strip() or None

            src_raw = _nested_desc(rec, "ИсточникПривлечения")
            state_raw = _nested_desc(rec, "СостояниеЛида")
            outcome_raw = _nested_desc(rec, "ВариантЗавершения")

            # объект
            prop_id = prop_by_guid.get(rec.get("СЗН_ОбъектНедвижимости_Key"))

            # клиент (дедуп по телефону/почте)
            client = None
            if phone:
                np = _norm_phone(phone)
                if np:
                    for c in db.query(Client).filter(Client.phone.isnot(None)).all():
                        if _norm_phone(c.phone) == np:
                            client = c
                            break
            if not client and email:
                client = db.query(Client).filter(Client.email == email).first()

            # заметки
            notes = []
            for fld in ("Комментарий", "ОсновныеСведения", "ЗаметкиЗавершенияРаботы"):
                v = (rec.get(fld) or "").strip()
                if v:
                    notes.append(v)
            if src_raw:
                notes.append(f"1С источник: {src_raw}")
            if state_raw:
                notes.append(f"1С состояние: {state_raw}")

            fields = dict(
                client_id=client.id if client else None,
                property_id=prop_id,
                agent_id=admin.id,
                name=name[:250], phone=phone, email=email,
                source=_map_source(src_raw),
                status=_map_status(state_raw),
                outcome=(outcome_raw[:100] or None) if outcome_raw else None,
                notes=("\n".join(notes) or None),
                created_at=_created(rec.get("ДатаСоздания")) or datetime.utcnow(),
            )

            obj = db.query(Lead).filter(Lead.guid_1c == ref).first()
            if obj:
                for k, v in fields.items():
                    setattr(obj, k, v)
                updated += 1
            else:
                db.add(Lead(guid_1c=ref, **fields))
                created += 1

        db.commit()
    print(f"✅ Лиды из 1С: добавлено {created}, обновлено {updated}, пропущено {skipped}")
    print("ℹ️  Миграция разовая — на крон НЕ ставить.")


if __name__ == "__main__":
    run_import()

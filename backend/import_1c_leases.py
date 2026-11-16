#!/usr/bin/env python3
"""
import_1c_leases.py — импорт договоров аренды из 1С EvErp
(Document_СЗН_ЗаключениеДоговораАренды) → leases.

Важно: запускать ПОСЛЕ импорта объектов (import_1c.py) и клиентов
(import_1c_clients.py) — договоры ссылаются на объекты и клиентов по guid_1c.

Связи:
  ОбъектНедвижимости_Key → Property.guid_1c  (обязателен; если объекта нет — пропуск)
  Владелец_Key           → Client.guid_1c    → landlord_id
  Арендатор_Key          → Client.guid_1c    → tenant_id
Дедуп по source_ref = "1c:<Ref_Key>". Все записи — на Администратора.

Запуск (из backend, venv активен):  python import_1c_leases.py
"""
from __future__ import annotations

import base64
from datetime import date

import requests
import urllib3
from urllib.parse import quote
from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Agent, Client, Lease, Property

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

if not settings.odata_user or not settings.odata_pass:
    raise SystemExit("Не заданы ODATA_USER / ODATA_PASS в backend/.env")

DOC = f"{settings.odata_url}/{quote('Document_СЗН_ЗаключениеДоговораАренды')}"
PAGE = 1000
ZERO = "00000000-0000-0000-0000-000000000000"

SELECT = ",".join([
    "Ref_Key", "DeletionMark", "Posted", "Number", "Date",
    "Владелец_Key", "ОбъектНедвижимости_Key", "Арендатор_Key",
    "ДатаНачалаАренды", "ДатаЗавершенияАренды", "Статус", "Комментарий",
])


def _auth():
    creds = base64.b64encode(f"{settings.odata_user}:{settings.odata_pass}".encode()).decode()
    return {"Authorization": f"Basic {creds}", "Accept": "application/json"}


def odata_get(params: dict) -> dict:
    r = requests.get(DOC, headers=_auth(), params=params, verify=False, timeout=90)
    r.raise_for_status()
    return r.json()


def _iso(v):
    if not v:
        return None
    s = str(v)
    if s.startswith("0001"):
        return None
    return s[:10] if len(s) >= 10 else None


def _ref(v):
    """GUID из поля *_Key; пустой/нулевой → None."""
    return v if (v and v != ZERO) else None


def _status(raw: str, end_iso: str | None) -> str:
    t = (raw or "").lower()
    if any(k in t for k in ("растор", "отмен", "архив")):
        return "archived"
    if any(k in t for k in ("заверш", "оконч", "истёк", "истек", "законч")):
        return "expired"
    if any(k in t for k in ("сдан", "сдаётся", "сдается", "действ", "актив", "аренд")):
        return "active"
    # неизвестный статус — определяем по дате окончания
    if end_iso:
        try:
            if date.fromisoformat(end_iso) < date.today():
                return "expired"
        except ValueError:
            pass
    return "active"


def run_import():
    print("📥 Импорт договоров аренды из 1С EvErp…")
    records, skip = [], 0
    while True:
        batch = odata_get({"$format": "json", "$select": SELECT, "$top": PAGE, "$skip": skip}).get("value", [])
        records.extend(batch)
        print(f"  Получено: {len(records)}…")
        if len(batch) < PAGE:
            break
        skip += PAGE
    print(f"✅ Всего документов аренды из 1С: {len(records)}")

    created = updated = skipped_del = skipped_noprop = 0
    with Session(engine) as db:
        admin = (db.query(Agent).filter(Agent.role == "admin").first()
                 or db.query(Agent).first())
        if not admin:
            raise SystemExit("Нет администратора в базе.")

        # кэш связей guid → наш id
        prop_by_guid = {p.guid_1c: p.id for p in db.query(Property).filter(Property.guid_1c.isnot(None))}
        client_by_guid = {c.guid_1c: c.id for c in db.query(Client).filter(Client.guid_1c.isnot(None))}

        for rec in records:
            ref = rec.get("Ref_Key")
            if not ref or rec.get("DeletionMark"):
                skipped_del += 1
                continue

            obj_guid = _ref(rec.get("ОбъектНедвижимости_Key"))
            property_id = prop_by_guid.get(obj_guid)
            if not property_id:
                # объект обязателен — без него договор создать нельзя
                skipped_noprop += 1
                continue

            landlord_id = client_by_guid.get(_ref(rec.get("Владелец_Key")))
            tenant_id = client_by_guid.get(_ref(rec.get("Арендатор_Key")))

            end_iso = _iso(rec.get("ДатаЗавершенияАренды"))
            notes = []
            if rec.get("Number"):
                notes.append(f"Договор № {str(rec['Number']).strip()}")
            if (rec.get("Комментарий") or "").strip():
                notes.append(rec["Комментарий"].strip())

            fields = dict(
                property_id=property_id,
                landlord_id=landlord_id,
                tenant_id=tenant_id,
                contract_date=_iso(rec.get("Date")),
                move_in_date=_iso(rec.get("ДатаНачалаАренды")),
                end_date=end_iso,
                status=_status(rec.get("Статус"), end_iso),
                notes=("\n".join(notes) or None),
            )

            src = f"1c:{ref}"
            lease = db.query(Lease).filter(Lease.source_ref == src).first()
            if lease:
                for k, v in fields.items():
                    setattr(lease, k, v)
                updated += 1
            else:
                db.add(Lease(source_ref=src, agent_id=admin.id, **fields))
                created += 1

        db.commit()
    print(f"✅ Договоры: добавлено {created}, обновлено {updated}, "
          f"пропущено удалённых {skipped_del}, без объекта в CRM {skipped_noprop}")
    if skipped_noprop:
        print("   ⚠️ Часть договоров пропущена: их объекты ещё не импортированы. "
              "Сначала запусти import_1c.py и import_1c_clients.py, затем этот скрипт.")


if __name__ == "__main__":
    run_import()

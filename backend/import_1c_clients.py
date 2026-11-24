#!/usr/bin/env python3
"""
import_1c_clients.py — импорт контрагентов из 1С EvErp (Catalog_Контрагенты) → clients.

Телефон/почта берём из денормализованных полей контрагента
(НомерТелефонаДляПоиска / АдресЭПДляПоиска). Дедуп по Ref_Key (clients.guid_1c).
Все клиенты пишутся на Администратора (общий фонд).

Запуск (из backend, venv активен):  python import_1c_clients.py
"""
from __future__ import annotations

import base64

import requests
import urllib3
from urllib.parse import quote
from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Agent, Client, Lease

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

if not settings.odata_user or not settings.odata_pass:
    raise SystemExit("Не заданы ODATA_USER / ODATA_PASS в backend/.env")

CATALOG = f"{settings.odata_url}/{quote('Catalog_Контрагенты')}"
PAGE = 1000

SELECT = ",".join([
    "Ref_Key", "DeletionMark", "IsFolder", "Недействителен",
    "Description", "НаименованиеПолное", "ФИО",
    "НомерТелефонаДляПоиска", "АдресЭПДляПоиска", "КонтактнаяИнформация",
    "Покупатель", "Поставщик", "ПокупательПродажа",
    "ДатаРождения", "Комментарий", "ИНН", "ДокументУдостоверяющийЛичность",
])


def _phones(rec: dict):
    """Список телефонов из структурированной КонтактнаяИнформации (каждый отдельно).
    Fallback — разбор склеенного НомерТелефонаДляПоиска по границам израильских номеров."""
    import re as _re
    found = []
    for ci in rec.get("КонтактнаяИнформация") or []:
        if (ci.get("Тип") or "") == "Телефон":
            v = (ci.get("Представление") or "").strip()
            if v:
                found.append(v)
    if not found:
        blob = (rec.get("НомерТелефонаДляПоиска") or "").replace(" ", "")
        # израильские: +972XXXXXXXXX (972 + 8-9 цифр) или 0XXXXXXXXX
        found = _re.findall(r"(?:\+?972\d{8,9}|0\d{8,9})", blob)
    # нормализация: убрать дефисы/пробелы и прочее форматирование, оставить + и цифры;
    # дедуп по цифрам, сохраняя порядок
    seen, res = set(), []
    for v in found:
        key = _re.sub(r"\D", "", v)
        if not key or key in seen:
            continue
        seen.add(key)
        clean = ("+" if v.strip().startswith("+") else "") + key
        res.append(clean)
    return res


def _auth():
    creds = base64.b64encode(f"{settings.odata_user}:{settings.odata_pass}".encode()).decode()
    return {"Authorization": f"Basic {creds}", "Accept": "application/json"}


def odata_get(params: dict) -> dict:
    r = requests.get(CATALOG, headers=_auth(), params=params, verify=False, timeout=90)
    r.raise_for_status()
    return r.json()


def _iso_date(v):
    """1С-даты: '1985-07-02T00:00:00'; пустые — '0001-01-01T00:00:00'."""
    if not v:
        return None
    s = str(v)
    if s.startswith("0001"):
        return None
    return s[:10] if len(s) >= 10 else None


def _client_type(rec: dict) -> str:
    # Базовый тип по стандартным флагам 1С. Точную роль (Арендатор/Арендодатель),
    # заданную реквизитами расширения, OData не отдаёт — её ниже уточняем по договорам.
    buyer = bool(rec.get("Покупатель") or rec.get("ПокупательПродажа"))
    seller = bool(rec.get("Поставщик"))
    if seller and not buyer:
        return "seller"
    return "buyer"


def run_import():
    print("📥 Импорт контрагентов из 1С EvErp…")
    records, skip = [], 0
    while True:
        batch = odata_get({"$format": "json", "$select": SELECT, "$top": PAGE, "$skip": skip}).get("value", [])
        records.extend(batch)
        print(f"  Получено: {len(records)}…")
        if len(batch) < PAGE:
            break
        skip += PAGE
    print(f"✅ Всего контрагентов из 1С: {len(records)}")

    created = updated = skipped = 0
    with Session(engine) as db:
        admin = (db.query(Agent).filter(Agent.role == "admin").first()
                 or db.query(Agent).first())
        if not admin:
            raise SystemExit("Нет администратора в базе.")

        for rec in records:
            ref = rec.get("Ref_Key")
            if not ref or rec.get("DeletionMark") or rec.get("IsFolder") or rec.get("Недействителен"):
                skipped += 1
                continue

            name = (rec.get("НаименованиеПолное") or rec.get("Description")
                    or rec.get("ФИО") or "").strip() or "Без имени"

            notes = []
            if (rec.get("Комментарий") or "").strip():
                notes.append(rec["Комментарий"].strip())
            idnum = rec.get("ДокументУдостоверяющийЛичность") or rec.get("ИНН")
            if idnum:
                notes.append(f"ТЗ/ИНН: {idnum}")

            phones = _phones(rec)
            fields = dict(
                name=name[:250],
                phone=(phones[0] if phones else None),
                phones_extra=(", ".join(phones[1:]) or None),
                email=(rec.get("АдресЭПДляПоиска") or "").strip() or None,
                client_type=_client_type(rec),
                birth_date=_iso_date(rec.get("ДатаРождения")),
                notes=("\n".join(notes) or None),
            )

            obj = db.query(Client).filter(Client.guid_1c == ref).first()
            if obj:
                for k, v in fields.items():
                    setattr(obj, k, v)
                updated += 1
            else:
                db.add(Client(guid_1c=ref, agent_id=admin.id, **fields))
                created += 1

        db.commit()

        # ── Уточнение типа по договорам аренды ───────────────────────────────
        # Роли «Арендатор/Арендодатель» заданы в 1С реквизитами расширения и в
        # OData не видны. Но в импортированных договорах арендатор и владелец
        # связаны с клиентами по guid — отсюда достоверно проставляем тип:
        #   арендатор в договоре → renter, владелец → seller.
        tenant_ids = {l.tenant_id for l in
                      db.query(Lease).filter(Lease.tenant_id.isnot(None))}
        landlord_ids = {l.landlord_id for l in
                        db.query(Lease).filter(Lease.landlord_id.isnot(None))}
        retyped = 0
        for c in db.query(Client).all():
            new_type = "renter" if c.id in tenant_ids else (
                "seller" if c.id in landlord_ids else None)
            if new_type and c.client_type != new_type:
                c.client_type = new_type
                retyped += 1
        db.commit()
        print(f"   уточнено по договорам: арендаторов+владельцев — {retyped}")

    print(f"✅ Клиенты: добавлено {created}, обновлено {updated}, пропущено {skipped}")


if __name__ == "__main__":
    run_import()

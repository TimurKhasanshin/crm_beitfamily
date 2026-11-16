#!/usr/bin/env python3
"""
sync_1c_clients.py — синхронизация клиентов по выгрузке 1С (Контрагенты evRealty.xlsx):
  1) УДАЛЕНИЕ помеченных на удаление («пометка на удаление» = Yes).
  2) РОЛИ (тип клиента) по колонкам Арендодатель/Покупатель/Продавец/Арендатор.
     Приоритет при нескольких ролях (спрос важнее):
        Покупатель → buyer; иначе Арендатор → renter; иначе Продавец/Арендодатель → seller.

Сопоставление строки файла с клиентом CRM: по «Коду» (НФ-…) → Ref_Key (через OData
Контрагентов) → Client.guid_1c.

Файл кладём рядом со скриптом: backend/Контрагенты evRealty.xlsx
(или путь первым аргументом). Нужен пакет openpyxl.

Безопасность: удаление по умолчанию — СУХОЙ ПРОГОН. Реальное удаление — аргумент apply:
    python sync_1c_clients.py                       # dry-run, файл по умолчанию
    python sync_1c_clients.py apply                 # выполнить удаление
    python sync_1c_clients.py "/path/to.xlsx"       # другой путь, dry-run
    python sync_1c_clients.py "/path/to.xlsx" apply  # другой путь + удаление
Роли применяются всегда (безопасное обновление типа).
"""
from __future__ import annotations

import base64
import os
import sys

import openpyxl
import requests
import urllib3
from urllib.parse import quote
from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Client, Interest, Lead, Lease, Property, Showing, Task

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

if not settings.odata_user or not settings.odata_pass:
    raise SystemExit("Не заданы ODATA_USER / ODATA_PASS в backend/.env")

CONTR = f"{settings.odata_url}/{quote('Catalog_Контрагенты')}"
PAGE = 1000
DEFAULT_XLSX = "Контрагенты evRealty.xlsx"


def _auth():
    creds = base64.b64encode(f"{settings.odata_user}:{settings.odata_pass}".encode()).decode()
    return {"Authorization": f"Basic {creds}", "Accept": "application/json"}


def _code_to_guid() -> dict:
    """Code (НФ-…) → Ref_Key из OData Контрагентов."""
    out, skip = {}, 0
    while True:
        r = requests.get(CONTR, headers=_auth(), params={
            "$format": "json", "$select": "Ref_Key,Code", "$top": PAGE, "$skip": skip,
        }, verify=False, timeout=120)
        r.raise_for_status()
        batch = r.json().get("value", [])
        for c in batch:
            code = (c.get("Code") or "").strip()
            if code:
                out[code] = c["Ref_Key"]
        if len(batch) < PAGE:
            break
        skip += PAGE
    return out


def _yes(v) -> bool:
    return str(v).strip().lower() in ("yes", "да", "true", "1")


def _role_type(arendodat, pokup, prodav, arendat):
    """Приоритет: Покупатель → Арендатор → Продавец/Арендодатель."""
    if _yes(pokup):
        return "buyer"
    if _yes(arendat):
        return "renter"
    if _yes(prodav) or _yes(arendodat):
        return "seller"
    return None


def _read_xlsx(path: str) -> list[dict]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    out = []
    for r in rows[1:]:
        if not r or not r[0]:
            continue
        code, name, arendodat, pokup, prodav, arendat, nedeist, udal = (list(r) + [None] * 8)[:8]
        out.append({
            "code": str(code).strip(), "name": name,
            "type": _role_type(arendodat, pokup, prodav, arendat),
            "delete": _yes(udal),
        })
    return out


def run():
    args = [a for a in sys.argv[1:]]
    apply = "apply" in [a.lower() for a in args]
    paths = [a for a in args if a.lower() != "apply"]
    xlsx = paths[0] if paths else DEFAULT_XLSX
    if not os.path.exists(xlsx):
        raise SystemExit(f"Не найден файл выгрузки: {xlsx}")

    print(f"🔄 Синхронизация клиентов по файлу: {xlsx}")
    print(f"   Режим удаления: {'ВЫПОЛНЕНИЕ' if apply else 'СУХОЙ ПРОГОН'}")

    data = _read_xlsx(xlsx)
    print(f"   Строк в файле: {len(data)}")
    print("   Загрузка Code→Ref_Key из 1С…")
    code2guid = _code_to_guid()

    deleted = retyped = no_match = 0
    with Session(engine) as db:
        by_guid = {c.guid_1c: c for c in
                   db.query(Client).filter(Client.guid_1c.isnot(None)).all()}

        to_delete, to_type = [], []
        for row in data:
            guid = code2guid.get(row["code"])
            client = by_guid.get(guid) if guid else None
            if not client:
                no_match += 1
                continue
            if row["delete"]:
                to_delete.append(client)
            elif row["type"]:
                to_type.append((client, row["type"]))

        # ── 1. Удаление ──
        print(f"\n🗑  Под удаление (есть в CRM): {len(to_delete)}")
        for c in to_delete:
            print(f"    • {c.name} ({c.phone or '—'})")
        if apply:
            for c in to_delete:
                cid = c.id
                db.query(Property).filter(Property.owner_id == cid).update({"owner_id": None})
                db.query(Lease).filter(Lease.landlord_id == cid).update({"landlord_id": None})
                db.query(Lease).filter(Lease.tenant_id == cid).update({"tenant_id": None})
                db.query(Lead).filter(Lead.client_id == cid).update({"client_id": None})
                db.query(Task).filter(Task.client_id == cid).update({"client_id": None})
                db.query(Interest).filter(Interest.client_id == cid).delete()
                db.query(Showing).filter(Showing.client_id == cid).delete()
                db.delete(c)
                deleted += 1
            db.commit()
            print(f"   ✅ удалено: {deleted}")
        else:
            print("   (сухой прогон — не удалено; добавьте 'apply' чтобы выполнить)")

        # ── 2. Роли ──
        # заново читаем клиентов (часть могли удалить)
        alive = {c.id for c in db.query(Client.id).all()} if apply else None
        for client, newtype in to_type:
            if alive is not None and client.id not in alive:
                continue
            if client.client_type != newtype:
                client.client_type = newtype
                retyped += 1
        db.commit()

    print(f"\n👥 Тип уточнён у клиентов: {retyped}")
    print(f"ℹ️  Строк без совпадения в CRM: {no_match}")
    print("✅ Готово." + ("" if apply else "  Для удаления перезапустите с 'apply'."))


if __name__ == "__main__":
    run()

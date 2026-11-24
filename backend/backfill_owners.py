#!/usr/bin/env python3
"""
backfill_owners.py — восстановить связь объект→владелец из 1С, не трогая остального.

Читает из 1С только Ref_Key + ВладелецНедвижимости_Key объектов недвижимости и
проставляет Property.owner_id по совпадению Client.guid_1c (контрагент-владелец).

По умолчанию заполняет только пустых владельцев (не перетирает вручную выбранных).
Ключ --force перезаписывает owner_id данными из 1С у всех объектов.

Запуск (из backend, venv, учётка OData в .env):
  python backfill_owners.py            # заполнить недостающих
  python backfill_owners.py --force    # привести всех к значению из 1С
"""
from __future__ import annotations

import argparse
import base64

import requests
from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Client, Property

BASE = settings.odata_url.rstrip("/")
CATALOG = (
    f"{BASE}/Catalog_%D0%A1%D0%97%D0%9D_%D0%9E%D0%B1%D1%8A%D0%B5%D0%BA%D1%82%D1%8B"
    "%D0%9D%D0%B5%D0%B4%D0%B2%D0%B8%D0%B6%D0%B8%D0%BC%D0%BE%D1%81%D1%82%D0%B8"
)


def _get(params):
    creds = base64.b64encode(f"{settings.odata_user}:{settings.odata_pass}".encode()).decode()
    r = requests.get(CATALOG, params=params,
                     headers={"Authorization": f"Basic {creds}", "Accept": "application/json"},
                     verify=False, timeout=120)
    r.raise_for_status()
    return r.json()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="перезаписать владельца у всех объектов")
    args = ap.parse_args()
    requests.packages.urllib3.disable_warnings()

    # все пары (Ref_Key объекта → guid владельца)
    rows, skip = [], 0
    while True:
        batch = _get({"$format": "json", "$top": 1000, "$skip": skip,
                      "$select": "Ref_Key,ВладелецНедвижимости_Key"}).get("value", [])
        rows.extend(batch)
        if len(batch) < 1000:
            break
        skip += 1000
    print(f"Объектов в 1С: {len(rows)}")

    ZERO = "00000000-0000-0000-0000-000000000000"
    with Session(engine) as db:
        client_by_guid = {c.guid_1c: c.id for c in
                          db.query(Client).filter(Client.guid_1c.isnot(None)).all()}
        set_cnt = missing_client = no_prop = 0
        for row in rows:
            owner_guid = row.get("ВладелецНедвижимости_Key")
            if not owner_guid or owner_guid == ZERO:
                continue
            owner_id = client_by_guid.get(owner_guid)
            if not owner_id:
                missing_client += 1
                continue
            prop = db.query(Property).filter_by(guid_1c=row["Ref_Key"]).first()
            if not prop:
                no_prop += 1
                continue
            if prop.owner_id == owner_id:
                continue
            if prop.owner_id and not args.force:
                continue   # уже есть владелец — не трогаем без --force
            prop.owner_id = owner_id
            set_cnt += 1
        db.commit()
    print(f"✅ Проставлено владельцев: {set_cnt} | "
          f"владелец-клиент не найден в CRM: {missing_client} | "
          f"объект не найден в CRM: {no_prop}")


if __name__ == "__main__":
    main()

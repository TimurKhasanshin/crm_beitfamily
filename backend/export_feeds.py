#!/usr/bin/env python3
"""
export_feeds.py — выгрузка каталогов в CSV-файлы из терминала.

Создаёт те же фиды, что отдаёт сервер, но в виде файлов на диске:
  facebook-homelistings.csv  — каталог недвижимости Facebook (Home Listings)
  whatsapp-catalog.csv       — товарный каталог WhatsApp

Фильтр тот же: статус active + «Маркетинг активен» + включённый канал + цена > 0 + есть http-фото.

Базовый адрес для ссылок на объекты берётся из:
  аргумент --base, либо FRONTEND_BASE_URL из .env, либо по умолчанию https://crm.beitfamily.co.il

Запуск (из backend, venv активен):
  python export_feeds.py                       # файлы рядом, база по умолчанию
  python export_feeds.py --out /путь/к/папке   # куда класть файлы
  python export_feeds.py --base https://crm.beitfamily.co.il
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os

from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Property
from routers.feed import (
    IMAGE_COLS, MAX_IMAGES, _availability, _feed_ready, _photos, _safe_desc, _PTYPE,
)


def _base_url(cli_base: str | None) -> str:
    base = cli_base or settings.frontend_base_url or "https://crm.beitfamily.co.il"
    return base.rstrip("/")


def _facebook_rows(db: Session, base: str) -> tuple[list[str], list[list], int]:
    headers = [
        "home_listing_id", "name", "description", "availability", "address",
        "latitude", "longitude", "url", "price", "currency",
        "property_type", "listing_type", "num_beds", "num_baths",
        "area_size", "area_unit",
    ] + IMAGE_COLS
    rows, count = [], 0
    q = db.query(Property).filter(
        Property.status == "active",
        Property.marketing_active == True,    # noqa: E712
        Property.publish_facebook == True,    # noqa: E712
    ).all()
    for p in q:
        if not _feed_ready(p):
            continue
        photos = _photos(p)
        addr = json.dumps({
            "addr1": (p.address_he or p.address or "").strip() or "—",
            "city": (p.city_he or p.city or "").strip() or "—",
            "region": (p.neighborhood or "").strip() or (p.city or ""),
            "country": "IL", "postal_code": "",
        }, ensure_ascii=False)
        row = [
            p.id, (p.title or p.address or "Объект")[:100], _safe_desc(p)[:5000],
            _availability(p), addr,
            p.latitude if p.latitude is not None else "",
            p.longitude if p.longitude is not None else "",
            f"{base}/listing/{p.id}", int(p.price), p.price_currency or "ILS",
            _PTYPE.get(p.property_type, "other"),
            "for_sale_by_agent" if p.deal_type == "sale" else "for_rent_by_agent",
            p.rooms if p.rooms is not None else "",
            p.bathrooms if p.bathrooms is not None else "",
            p.area_sqm if p.area_sqm is not None else "", "SQM",
        ]
        row.extend((photos + [""] * MAX_IMAGES)[:MAX_IMAGES])
        rows.append(row)
        count += 1
    return headers, rows, count


def _whatsapp_rows(db: Session, base: str) -> tuple[list[str], list[list], int]:
    headers = ["id", "title", "description", "availability", "condition",
               "price", "link", "image_link", "additional_image_link", "brand"]
    rows, count = [], 0
    q = db.query(Property).filter(
        Property.status == "active",
        Property.marketing_active == True,    # noqa: E712
        Property.publish_whatsapp == True,    # noqa: E712
    ).all()
    for p in q:
        if not _feed_ready(p):
            continue
        photos = _photos(p)
        addr = ", ".join([x for x in [(p.address_he or p.address), (p.city_he or p.city)] if x])
        rows.append([
            p.id, (p.title or addr or "Объект")[:150], _safe_desc(p)[:9000],
            "in stock", "new", f"{int(p.price)} {p.price_currency or 'ILS'}",
            f"{base}/listing/{p.id}", photos[0], ",".join(photos[1:10]), "Beit Family",
        ])
        count += 1
    return headers, rows, count


def _write_csv(path: str, headers: list[str], rows: list[list]):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=".", help="папка для файлов фидов")
    ap.add_argument("--base", default=None, help="базовый URL (для ссылок на объекты)")
    args = ap.parse_args()
    base = _base_url(args.base)
    os.makedirs(args.out, exist_ok=True)

    with Session(engine) as db:
        fb_h, fb_r, fb_n = _facebook_rows(db, base)
        wa_h, wa_r, wa_n = _whatsapp_rows(db, base)

    fb_path = os.path.join(args.out, "facebook-homelistings.csv")
    wa_path = os.path.join(args.out, "whatsapp-catalog.csv")
    _write_csv(fb_path, fb_h, fb_r)
    _write_csv(wa_path, wa_h, wa_r)

    print(f"🌐 База ссылок: {base}")
    print(f"✅ Facebook Home Listings: {fb_n} объектов → {fb_path}")
    print(f"✅ WhatsApp каталог:        {wa_n} объектов → {wa_path}")


if __name__ == "__main__":
    main()

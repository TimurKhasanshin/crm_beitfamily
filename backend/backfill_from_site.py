#!/usr/bin/env python3
"""
backfill_from_site.py — разовая сверка объектов CRM с сайтом beitfamily.co.il ЧЕРЕЗ API.

Зачем: старый импорт с сайта (import_site.py, парсинг HTML) не сохранил цены.
У сайта есть API с ценами (price_en=$, price_ru=₽, price_he=₪), external_id и
готовыми описаниями на трёх языках — читаем оттуда и дозаполняем CRM.

Что делает для каждого объекта с сайта:
  • находит объект в CRM по external_id (site_external_id или guid_1c='site:<uuid>');
  • проставляет site_external_id (связь для будущих выгрузок);
  • если цена в CRM пустая/0 — ставит цену и валюту с сайта (первое ненулевое из
    ₪→USD… см. ниже; по умолчанию берём ₪, затем $, затем ₽);
  • переносит витринные поля: site_name_<lang>, site_desc_<lang> (как есть на сайте);
  • НЕ трогает внутренние title/описание/фото и ничего не создаёт на сайте.

Цена: в CRM одно поле price+валюта. Берём первое ненулевое из сайта в порядке
ILS(price_he) → USD(price_en) → RUB(price_ru). Существующую ненулевую цену в CRM
по умолчанию НЕ перезаписываем (только заполняем пустую); ключ --force-price меняет.

Запуск (из backend, venv, учётка сайта в .env — SITE_API_USER/SITE_API_PASS):
  python backfill_from_site.py --dry-run     # показать, что изменится
  python backfill_from_site.py               # применить
  python backfill_from_site.py --force-price # перезаписывать и ненулевые цены
"""
from __future__ import annotations

import argparse

from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Property
from push_to_site import SiteClient, SiteError

# Приоритет валют: (поле на сайте, код валюты в CRM)
PRICE_PRIORITY = [("price_he", "ILS"), ("price_en", "USD"), ("price_ru", "RUB")]


def _pick_price(row: dict) -> tuple[float, str] | None:
    for field, code in PRICE_PRIORITY:
        v = row.get(field)
        if v:  # ненулевое и не None
            return float(v), code
    return None


def _find_prop(db: Session, ext: str) -> Property | None:
    p = db.query(Property).filter(Property.site_external_id == ext).first()
    if p:
        return p
    return db.query(Property).filter(Property.guid_1c == f"site:{ext}").first()


def main():
    ap = argparse.ArgumentParser(description="Сверка CRM с сайтом через API (цены, описания)")
    ap.add_argument("--dry-run", action="store_true", help="показать изменения, не писать в БД")
    ap.add_argument("--force-price", action="store_true", help="перезаписывать и ненулевые цены")
    args = ap.parse_args()

    client = SiteClient(settings.site_api_base, settings.site_api_user, settings.site_api_pass)
    try:
        client.login()
        rows = client.list_realty()
    except SiteError as e:
        print(f"❌ {e}")
        raise SystemExit(1)

    print(f"🌐 Объектов на сайте (API): {len(rows)}\n")

    matched = price_set = content_set = linked = 0
    with Session(engine) as db:
        for row in rows:
            ext = row.get("external_id")
            if not ext:
                continue
            p = _find_prop(db, ext)
            if not p:
                continue
            matched += 1
            changes = []

            if not p.site_external_id:
                p.site_external_id = ext
                linked += 1
                changes.append("link external_id")

            pr = _pick_price(row)
            if pr and (args.force_price or not p.price):
                if p.price != pr[0] or p.price_currency != pr[1]:
                    changes.append(f"price {p.price}{p.price_currency} → {pr[0]}{pr[1]}")
                    p.price = pr[0]
                    p.price_currency = pr[1]
                    price_set += 1

            # три цены сайта (USD/RUB/ILS) — переносим как есть
            for fld, key in (("site_price_usd", "price_en"),
                             ("site_price_rub", "price_ru"),
                             ("site_price_ils", "price_he")):
                v = row.get(key)
                if v and (args.force_price or not getattr(p, fld)):
                    setattr(p, fld, int(v))

            touched_content = False
            for lang in ("en", "ru", "he"):
                nm = row.get(f"name_{lang}")
                ds = row.get(f"description_{lang}")
                if nm and not getattr(p, f"site_name_{lang}"):
                    setattr(p, f"site_name_{lang}", nm)
                    touched_content = True
                if ds and not getattr(p, f"site_desc_{lang}"):
                    setattr(p, f"site_desc_{lang}", ds)
                    touched_content = True
            if touched_content:
                content_set += 1
                changes.append("site-контент (назв./описания)")

            if changes:
                print(f"• {p.id}  [{ext[:8]}…]  {'; '.join(changes)}")

        if args.dry_run:
            db.rollback()
            print(f"\n🔎 DRY-RUN (ничего не сохранено). Совпало {matched}, "
                  f"цен к заполнению {price_set}, контента {content_set}, связей {linked}.")
        else:
            db.commit()
            print(f"\n✅ Готово. Совпало {matched}, проставлено цен {price_set}, "
                  f"перенесено контента {content_set}, связей external_id {linked}.")


if __name__ == "__main__":
    main()

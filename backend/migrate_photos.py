#!/usr/bin/env python3
"""
migrate_photos.py — разовый перенос фото из CSV-колонок в таблицу PropertyPhoto.

Берёт у каждого объекта photo_urls (все) и site_photos (выбранные для сайта) и
создаёт строки PropertyPhoto (как внешние ссылки url=...). Главная — первая в
photo_urls. Если site_photos пусто — считаем, что на сайт идут все фото (как
работало раньше), и ставим is_site=True всем.

Идемпотентно: объекты, у которых уже есть строки фото, пропускаются.

Запуск (из backend, venv):  python migrate_photos.py
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database import engine
from models import Property, PropertyPhoto
from photos import recompute_property_photos


def _split(s: str | None) -> list[str]:
    return [u.strip() for u in (s or "").split(",") if u.strip()]


def main():
    created = recomputed = touched = 0
    with Session(engine) as db:
        for prop in db.query(Property).all():
            if prop.photos:              # уже перенесён — только пересчитаем CSV
                recompute_property_photos(prop)
                recomputed += 1
                continue
            urls = _split(prop.photo_urls)
            if not urls:
                continue
            site = set(_split(prop.site_photos))
            all_to_site = not site       # site_photos пусто → все на сайт (старое поведение)
            for i, u in enumerate(urls):
                photo = PropertyPhoto(
                    url=u, source="import", is_main=(i == 0), sort_order=i,
                    is_site=(all_to_site or u in site),
                )
                photo.property = prop    # связь → сразу попадает в prop.photos
                db.add(photo)
                created += 1
            touched += 1
            recompute_property_photos(prop)
        db.commit()
    print(f"✅ Перенос фото завершён. Объектов затронуто: {touched}, "
          f"строк создано: {created}, пересчитано существующих: {recomputed}.")


if __name__ == "__main__":
    main()

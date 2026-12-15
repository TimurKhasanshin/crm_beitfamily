#!/usr/bin/env python3
"""
import_photos_from_folder.py — импорт фото объектов из папки, выгруженной из 1С.

Структура папки (как её создаёт обработка выгрузки из 1С):
    <КАТАЛОГ>/<ГуидОбъекта>/<индекс>_<реф>.jpg
    <КАТАЛОГ>/<ГуидОбъекта>/...

Имя подпапки — это GUID объекта недвижимости в 1С (ВладелецФайла), совпадает
с Property.guid_1c у нас. Файлы внутри сортируются по имени (индекс картинки),
сжимаются и складываются в media, привязываются к объекту.

Идемпотентно: объект, у которого уже есть импортированные фото (source='import'),
пропускается — если не задан --force.

Запуск (из backend, venv активен):
    python import_photos_from_folder.py /путь/к/photos_out
    python import_photos_from_folder.py /путь/к/photos_out --force
    python import_photos_from_folder.py /путь/к/photos_out --limit 5
"""
from __future__ import annotations

import argparse
import os

from sqlalchemy.orm import Session

import photos as photos_mod
from database import engine
from models import Property, PropertyPhoto

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF", b"GIF8", b"BM")


def _is_image_file(path: str) -> bool:
    if os.path.splitext(path)[1].lower() not in IMAGE_EXT:
        return False
    try:
        with open(path, "rb") as f:
            head = f.read(12)
    except OSError:
        return False
    return any(head.startswith(m) or (m == b"RIFF" and head[:4] == b"RIFF") for m in MAGIC)


def run(folder: str, force: bool, limit: int | None):
    if not os.path.isdir(folder):
        raise SystemExit(f"Папка не найдена: {folder}")

    guids = sorted(
        d for d in os.listdir(folder)
        if os.path.isdir(os.path.join(folder, d))
    )
    if limit:
        guids = guids[:limit]

    done = saved = skipped = no_obj = empty = 0
    with Session(engine) as db:
        for guid in guids:
            sub = os.path.join(folder, guid)
            files = sorted(
                os.path.join(sub, f) for f in os.listdir(sub)
                if _is_image_file(os.path.join(sub, f))
            )
            if not files:
                empty += 1
                continue

            prop = db.query(Property).filter(Property.guid_1c == guid).first()
            if not prop:
                no_obj += 1
                continue

            has_import = db.query(PropertyPhoto).filter(
                PropertyPhoto.property_id == prop.id,
                PropertyPhoto.source == "import",
            ).first()
            if has_import and not force:
                skipped += 1
                continue

            got = False
            for path in files:
                try:
                    with open(path, "rb") as fh:
                        data = fh.read()
                    if not data:
                        continue
                    photos_mod.add_uploaded_photo(db, prop, data, source="import", is_site=False)
                    saved += 1
                    got = True
                except Exception as e:  # noqa: BLE001
                    print(f"   ! {guid}/{os.path.basename(path)}: {e}")
            if got:
                photos_mod.recompute_property_photos(prop)
                done += 1
        db.commit()

    print(
        f"✅ Готово. Объектов с фото: {done}, фото сохранено: {saved}, "
        f"пропущено (уже импортированы): {skipped}, "
        f"объект не найден: {no_obj}, пустых папок: {empty}"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="Путь к папке photos_out")
    ap.add_argument("--force", action="store_true", help="перезалить у объектов с импортом")
    ap.add_argument("--limit", type=int, default=None, help="ограничить число объектов (тест)")
    args = ap.parse_args()
    run(args.folder, args.force, args.limit)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
import_1c_photos.py — импорт фотографий объектов из 1С EvErp → Beit CRM.

В 1С у каждого объекта есть присоединённые файлы-картинки
(Catalog «Присоединённые файлы (Объекты недвижимости)»), а сам бинарь лежит
в регистре «Двоичные данные файлов» (владелец = присоединённый файл).

Стандартная OData 1С часто НЕ отдаёт двоичные поля (ValueStorage) — они
приходят пустыми. Поэтому скрипт пробует получить байты картинки несколькими
способами по очереди и сам сообщает, какой сработал:

  1) Base64-поле на самом присоединённом файле
     (ФайлХранилище_Base64Data / ХранилищеФайла_Base64Data / Данные_Base64Data);
  2) регистр сведений двоичных данных (если он опубликован в OData),
     имя задаётся в .env: C1_BINREG=InformationRegister_ДвоичныеДанныеФайлов,
     поле-ссылка на владельца — C1_BINREG_OWNER (по умолчанию ВладелецДанных);
  3) HTTP-сервис 1С, который по GUID присоединённого файла отдаёт сырые байты;
     шаблон URL в .env: C1_FILE_URL=https://host/base/hs/files?ref={ref}

Сопоставление: присоединённый файл → объект по ВладелецФайла_Key,
объект в CRM — по Property.guid_1c. Идемпотентно: объект, у которого уже есть
импортированные фото (source='import'), пропускается, если не задан --force.

Запуск (из backend, venv активен):
    python import_1c_photos.py              # импорт
    python import_1c_photos.py --probe      # только диагностика: что отдаёт OData
    python import_1c_photos.py --force      # перезалить фото у объектов с импортом
    python import_1c_photos.py --limit 5    # ограничить число объектов (тест)
"""
from __future__ import annotations

import argparse
import base64
import os
import sys
from urllib.parse import quote

import requests
import urllib3
from sqlalchemy.orm import Session

import photos as photos_mod
from config import settings
from database import engine
from models import Property, PropertyPhoto

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE = settings.odata_url.rstrip("/")
USER = settings.odata_user
PASS = settings.odata_pass

# Каталог присоединённых файлов объектов недвижимости (кириллица → %-кодирование)
FILES_CATALOG = "Catalog_" + quote("СЗН_ОбъектыНедвижимостиПрисоединенныеФайлы")

# Необязательные настройки из окружения (не хранятся в коде)
C1_BINREG       = os.getenv("C1_BINREG", "")            # напр. InformationRegister_ДвоичныеДанныеФайлов
C1_BINREG_OWNER = os.getenv("C1_BINREG_OWNER", "ВладелецДанных")
C1_FILE_URL     = os.getenv("C1_FILE_URL", "")          # напр. https://host/base/hs/files?ref={ref}

IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "gif", "bmp"}
_BASE64_FIELDS = ("ФайлХранилище_Base64Data", "ХранилищеФайла_Base64Data",
                  "Данные_Base64Data", "ДвоичныеДанные_Base64Data")


def _auth():
    creds = base64.b64encode(f"{USER}:{PASS}".encode()).decode()
    return {"Authorization": f"Basic {creds}"}


def _get(url, params=None, raw=False, retries=3):
    last = None
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params or {},
                             headers={**_auth(), **({} if raw else {"Accept": "application/json"})},
                             verify=False, timeout=180)
        except requests.exceptions.RequestException as e:  # noqa: BLE001
            last = e
            continue
        # 504/502/503 — шлюз/сервер не успел, пробуем ещё раз
        if r.status_code in (502, 503, 504):
            last = requests.HTTPError(f"{r.status_code} {r.reason}")
            continue
        return r
    if isinstance(last, Exception):
        raise last
    return r


def _is_image(ext: str) -> bool:
    return (ext or "").lower().lstrip(".") in IMAGE_EXT


# Только нужные поля — иначе 1С отдаёт тяжёлый ответ и уходит в таймаут
_LIST_SELECT = "Ref_Key,Расширение,Размер,ВладелецФайла_Key,ИндексКартинки"
_PAGE = 100


def _list_page(skip: int, top: int, select: bool = True):
    """Одна страница каталога; при ошибке $select повторяет без него."""
    params = {"$format": "json", "$top": str(top), "$skip": str(skip),
              "$orderby": "Ref_Key"}
    if select:
        params["$select"] = _LIST_SELECT
    r = _get(f"{BASE}/{FILES_CATALOG}", params)
    if r.status_code == 400 and select:  # неверное поле в $select — повторяем без него
        return _list_page(skip, top, select=False)
    r.raise_for_status()
    return r.json().get("value", [])


def list_files(page: int = _PAGE) -> list[dict]:
    """Все присоединённые файлы объектов (метаданные), постранично."""
    out, skip = [], 0
    while True:
        rows = _list_page(skip, page)
        if not rows:
            break
        out.extend(rows)
        if len(rows) < page:
            break
        skip += page
    return out


def fetch_bytes(f: dict) -> tuple[bytes | None, str]:
    """Пробует достать байты картинки для одного файла. Возвращает (данные, способ)."""
    ref = f.get("Ref_Key")
    # 1) base64 прямо на файле
    for fld in _BASE64_FIELDS:
        v = f.get(fld)
        if v:
            try:
                return base64.b64decode(v), f"base64:{fld}"
            except Exception:
                pass
    # 1b) добираем файл целиком (вдруг base64-поле не пришло в списке)
    if ref:
        rr = _get(f"{BASE}/{FILES_CATALOG}(guid'{ref}')", {"$format": "json"})
        if rr.status_code == 200:
            full = rr.json()
            for fld in _BASE64_FIELDS:
                v = full.get(fld)
                if v:
                    try:
                        return base64.b64decode(v), f"base64-full:{fld}"
                    except Exception:
                        pass
    # 2) регистр двоичных данных
    if C1_BINREG and ref:
        for owner_fld in (C1_BINREG_OWNER + "_Key", C1_BINREG_OWNER):
            rr = _get(f"{BASE}/{C1_BINREG}", {
                "$format": "json", "$top": "1",
                "$filter": f"{owner_fld} eq guid'{ref}'",
            })
            if rr.status_code != 200:
                continue
            rows = rr.json().get("value", [])
            if not rows:
                continue
            for k, v in rows[0].items():
                if "Base64Data" in k and v:
                    try:
                        return base64.b64decode(v), f"binreg:{k}"
                    except Exception:
                        pass
    # 3) HTTP-сервис 1С
    if C1_FILE_URL and ref:
        rr = _get(C1_FILE_URL.format(ref=ref), raw=True)
        if rr.status_code == 200 and rr.content and len(rr.content) > 100:
            return rr.content, "http-service"
    return None, "—"


def probe():
    print("🔎 Диагностика выгрузки фото из 1С")
    print("   OData:", BASE)
    print("   C1_BINREG:", C1_BINREG or "(не задан)")
    print("   C1_FILE_URL:", C1_FILE_URL or "(не задан)")
    # лёгкая проверка: берём несколько строк, а не весь каталог (он большой → 504)
    sample = None
    for skip in (0, 100, 200):
        try:
            rows = _list_page(skip, 50)
        except Exception as e:  # noqa: BLE001
            print("   ⚠ не удалось получить список:", str(e)[:120])
            return
        imgs = [f for f in rows if _is_image(f.get("Расширение"))]
        print(f"   Страница skip={skip}: строк {len(rows)}, из них картинок {len(imgs)}")
        if imgs:
            sample = imgs[0]
            break
        if len(rows) < 50:
            break
    if not sample:
        print("   Картинок не найдено в первых строках каталога.")
        return
    print("   Пробный файл:", sample.get("Ref_Key"), "·", sample.get("Расширение"),
          "·", sample.get("Размер"), "байт")
    print("   Поля файла:", ", ".join(sample.keys()))
    data, how = fetch_bytes(sample)
    if data:
        print(f"   ✅ Байты получены способом «{how}»: {len(data)} байт, старт {data[:4]!r}")
        print("   → импорт возможен, запускайте без --probe")
    else:
        print("   ❌ Ни один способ не вернул байты.")
        print("   Нужно на стороне 1С: либо опубликовать регистр «Двоичные данные файлов»")
        print("   в стандартном интерфейсе OData (и задать C1_BINREG в .env),")
        print("   либо добавить HTTP-сервис, отдающий файл по GUID (и задать C1_FILE_URL).")


def stats():
    print("📊 Статистика фото объектов в 1С (только метаданные, ничего не меняем)")
    files = list_files()
    total = len(files)
    imgs = [f for f in files if _is_image(f.get("Расширение"))]
    owners: dict[str, int] = {}
    for f in imgs:
        o = f.get("ВладелецФайла_Key") or f.get("ВладелецФайла")
        if o:
            owners[o] = owners.get(o, 0) + 1
    print(f"   Присоединённых файлов всего: {total}")
    print(f"   Из них картинок: {len(imgs)}")
    print(f"   Объектов с хотя бы одной картинкой: {len(owners)}")
    if owners:
        cnts = sorted(owners.values())
        avg = sum(cnts) / len(cnts)
        print(f"   Фото на объект: мин {cnts[0]}, макс {cnts[-1]}, в среднем {avg:.1f}")
    # сверка с нашей базой по guid_1c
    with Session(engine) as db:
        have = {g[0] for g in db.query(Property.guid_1c).filter(Property.guid_1c.isnot(None)).all()}
    matched = [o for o in owners if o in have]
    matched_photos = sum(owners[o] for o in matched)
    print(f"   Из них есть в нашей базе (по guid_1c): {len(matched)} объектов, {matched_photos} фото")
    print(f"   Нет соответствия в нашей базе: {len(owners) - len(matched)} объектов")
    ext: dict[str, int] = {}
    for f in files:
        e = (f.get("Расширение") or "?").lower()
        ext[e] = ext.get(e, 0) + 1
    print("   Расширения:", ", ".join(f"{k}:{v}" for k, v in sorted(ext.items(), key=lambda x: -x[1])))


def run_import(force: bool, limit: int | None):
    files = list_files()
    imgs = [f for f in files if _is_image(f.get("Расширение"))]
    # группируем по объекту-владельцу, сортируем по индексу картинки
    by_owner: dict[str, list[dict]] = {}
    for f in imgs:
        owner = f.get("ВладелецФайла_Key") or f.get("ВладелецФайла")
        if owner:
            by_owner.setdefault(owner, []).append(f)
    for lst in by_owner.values():
        lst.sort(key=lambda x: (x.get("ИндексКартинки") or 0))

    done = saved = skipped = nobytes = noobj = 0
    with Session(engine) as db:
        owners = list(by_owner.items())
        if limit:
            owners = owners[:limit]
        for owner_guid, flist in owners:
            prop = db.query(Property).filter(Property.guid_1c == owner_guid).first()
            if not prop:
                noobj += 1
                continue
            has_import = db.query(PropertyPhoto).filter(
                PropertyPhoto.property_id == prop.id,
                PropertyPhoto.source == "import",
            ).first()
            if has_import and not force:
                skipped += 1
                continue
            got_any = False
            for f in flist:
                data, how = fetch_bytes(f)
                if not data:
                    nobytes += 1
                    continue
                try:
                    photos_mod.add_uploaded_photo(db, prop, data, source="import", is_site=False)
                    saved += 1
                    got_any = True
                except Exception as e:  # noqa: BLE001
                    print(f"   ! {prop.id}: ошибка сохранения — {e}")
            if got_any:
                photos_mod.recompute_property_photos(prop)
                done += 1
        db.commit()
    print(f"✅ Готово. Объектов с фото: {done}, фото сохранено: {saved}, "
          f"пропущено (уже импортированы): {skipped}, "
          f"объект не найден: {noobj}, без байтов: {nobytes}")


def main():
    if not USER or not PASS:
        raise SystemExit("Не заданы ODATA_USER / ODATA_PASS в backend/.env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="только диагностика")
    ap.add_argument("--stats", action="store_true", help="статистика: сколько фото и у скольких объектов")
    ap.add_argument("--force", action="store_true", help="перезалить фото у объектов с импортом")
    ap.add_argument("--limit", type=int, default=None, help="ограничить число объектов")
    args = ap.parse_args()
    if args.probe:
        probe()
    elif args.stats:
        stats()
    else:
        run_import(args.force, args.limit)


if __name__ == "__main__":
    main()

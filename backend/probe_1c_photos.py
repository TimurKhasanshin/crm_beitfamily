#!/usr/bin/env python3
"""
probe_1c_photos.py — разведка: есть ли фото объектов в 1С и как они отдаются по OData.

Ничего не меняет. Печатает:
  1) какие наборы сущностей (entity sets) похожи на «присоединённые файлы»/«фото»;
  2) поля одной записи такого набора (чтобы понять, где владелец и как достать бинарник);
  3) поля одной записи каталога объектов недвижимости (вдруг фото там же).

Запуск на проде (из backend, venv, учётка OData в .env):
    python probe_1c_photos.py
"""
from __future__ import annotations

import base64
import json

import requests

from config import settings

BASE = settings.odata_url.rstrip("/")
USER = settings.odata_user
PASS = settings.odata_pass

CATALOG_PROPS = (
    f"{BASE}/Catalog_%D0%A1%D0%97%D0%9D_%D0%9E%D0%B1%D1%8A%D0%B5%D0%BA%D1%82%D1%8B"
    "%D0%9D%D0%B5%D0%B4%D0%B2%D0%B8%D0%B6%D0%B8%D0%BC%D0%BE%D1%81%D1%82%D0%B8"
)


def _get(url: str, params: dict | None = None):
    creds = base64.b64encode(f"{USER}:{PASS}".encode()).decode()
    r = requests.get(
        url, params=params or {},
        headers={"Authorization": f"Basic {creds}", "Accept": "application/json"},
        verify=False, timeout=60,
    )
    r.raise_for_status()
    return r.json()


def main():
    if not USER or not PASS:
        print("❌ Нет ODATA_USER/ODATA_PASS в .env")
        return
    requests.packages.urllib3.disable_warnings()  # self-signed cert у 1С

    # 1) список всех entity sets
    root = _get(BASE + "/", {"$format": "json"})
    names = [e.get("name", "") for e in root.get("value", [])]
    kw = ("Файл", "Фото", "Присоедин", "File", "Photo", "Изображ", "Картин")
    hits = [n for n in names if any(k.lower() in n.lower() for k in kw)]
    print(f"Всего наборов: {len(names)}")
    print("\n=== Похоже на файлы/фото ===")
    for n in hits:
        print(" •", n)
    if not hits:
        print(" (ничего не найдено по ключевым словам — пришлите также общий список ниже)")
        print("\n=== Первые 60 наборов (для ориентира) ===")
        for n in names[:60]:
            print("   ", n)

    # 2) поля одной записи первого файлового набора
    for n in hits:
        try:
            d = _get(f"{BASE}/{n}", {"$format": "json", "$top": "1"})
            rows = d.get("value", [])
            print(f"\n=== Поля записи набора «{n}» (top 1) ===")
            if rows:
                for k, v in rows[0].items():
                    sv = str(v)
                    print(f"   {k}: {sv[:70]}")
            else:
                print("   (пусто)")
        except Exception as e:
            print(f"   ! {n}: {e}")

    # 3) поля записи каталога объектов (вдруг фото/картинка прямо в карточке)
    try:
        d = _get(CATALOG_PROPS, {"$format": "json", "$top": "1"})
        rows = d.get("value", [])
        print("\n=== Поля записи каталога объектов (top 1) ===")
        if rows:
            for k in rows[0].keys():
                print("   ", k)
    except Exception as e:
        print("   ! Каталог объектов:", e)


if __name__ == "__main__":
    main()

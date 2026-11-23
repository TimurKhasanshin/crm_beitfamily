#!/usr/bin/env python3
"""
probe_1c_binary.py — проверка, что бинарник присоединённого файла достаётся по OData
при запросе ОДНОЙ записи (ФайлХранилище_Base64Data). Ничего не меняет.

Запуск: python probe_1c_binary.py
"""
from __future__ import annotations

import base64

import requests

from config import settings

BASE = settings.odata_url.rstrip("/")
USER = settings.odata_user
PASS = settings.odata_pass
FILES = f"{BASE}/Catalog_%D0%A1%D0%97%D0%9D_%D0%9E%D0%B1%D1%8A%D0%B5%D0%BA%D1%82%D1%8B%D0%9D%D0%B5%D0%B4%D0%B2%D0%B8%D0%B6%D0%B8%D0%BC%D0%BE%D1%81%D1%82%D0%B8%D0%9F%D1%80%D0%B8%D1%81%D0%BE%D0%B5%D0%B4%D0%B8%D0%BD%D0%B5%D0%BD%D0%BD%D1%8B%D0%B5%D0%A4%D0%B0%D0%B9%D0%BB%D1%8B"


def _get(url, params=None):
    creds = base64.b64encode(f"{USER}:{PASS}".encode()).decode()
    r = requests.get(url, params=params or {},
                     headers={"Authorization": f"Basic {creds}", "Accept": "application/json"},
                     verify=False, timeout=120)
    r.raise_for_status()
    return r.json()


def main():
    requests.packages.urllib3.disable_warnings()
    # берём первую запись-картинку
    lst = _get(FILES, {"$format": "json", "$top": "5",
                       "$select": "Ref_Key,Расширение,Размер,ВладелецФайла_Key,ИндексКартинки"})
    rows = lst.get("value", [])
    print(f"Записей получено: {len(rows)}")
    img = next((r for r in rows if (r.get("Расширение") or "").lower() in ("jpg", "jpeg", "png", "webp")), None)
    if not img:
        print("Нет картинок в первых записях:", [r.get("Расширение") for r in rows])
        return
    ref = img["Ref_Key"]
    print(f"Проверяем файл {ref} (расш. {img.get('Расширение')}, размер {img.get('Размер')}, "
          f"владелец {img.get('ВладелецФайла_Key')})")

    # GET одной записи — должно прийти ФайлХранилище_Base64Data
    one = _get(f"{FILES}(guid'{ref}')", {"$format": "json"})
    b64 = one.get("ФайлХранилище_Base64Data") or ""
    print(f"ФайлХранилище_Base64Data: длина base64 = {len(b64)}")
    if b64:
        raw = base64.b64decode(b64)
        sig = raw[:4]
        kind = ("JPEG" if sig[:3] == b"\xff\xd8\xff" else
                "PNG" if sig[:4] == b"\x89PNG" else
                "WEBP" if raw[8:12] == b"WEBP" else f"? {sig!r}")
        print(f"✅ Бинарник достаётся: {len(raw)} байт, формат {kind}")
    else:
        print("⚠️ Пусто. Проверим другие поля-хранилища:")
        for k, v in one.items():
            if "Base64Data" in k:
                print(f"   {k}: len={len(str(v))}")


if __name__ == "__main__":
    main()

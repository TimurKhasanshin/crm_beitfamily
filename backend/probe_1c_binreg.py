#!/usr/bin/env python3
"""
probe_1c_binreg.py — ищем, где в 1С лежит бинарник присоединённого файла
(регистр двоичных данных / версии файлов). Ничего не меняет.

Запуск: python probe_1c_binreg.py
"""
from __future__ import annotations

import base64

import requests

from config import settings

BASE = settings.odata_url.rstrip("/")
USER = settings.odata_user
PASS = settings.odata_pass
FILE_REF = "47ae0307-a43a-11ee-94bd-6045bdf2c2ae"   # известный файл-картинка из прошлой разведки


def _get(url, params=None):
    creds = base64.b64encode(f"{USER}:{PASS}".encode()).decode()
    r = requests.get(url, params=params or {},
                     headers={"Authorization": f"Basic {creds}", "Accept": "application/json"},
                     verify=False, timeout=120)
    return r


def main():
    requests.packages.urllib3.disable_warnings()

    # 1) какие наборы могут хранить бинарник
    root = _get(BASE + "/", {"$format": "json"}).json()
    names = [e.get("name", "") for e in root.get("value", [])]
    kw = ("Двоичн", "Хранил", "Binary", "Верси", "Данные", "Data")
    hits = [n for n in names if any(k.lower() in n.lower() for k in kw)]
    print("=== Наборы, похожие на хранилище бинарников ===")
    for n in hits:
        print(" •", n)

    # 2) пробуем достать данные по известному файлу из кандидатов-регистров
    cand = [n for n in hits if n.startswith("InformationRegister") or "Версии" in n or "Двоичн" in n]
    print("\n=== Пробуем достать бинарник по файлу", FILE_REF, "===")
    for n in cand:
        for flt in (f"Файл_Key eq guid'{FILE_REF}'", f"Файл eq guid'{FILE_REF}'",
                    f"Владелец_Key eq guid'{FILE_REF}'", f"Ссылка_Key eq guid'{FILE_REF}'"):
            r = _get(f"{BASE}/{n}", {"$format": "json", "$top": "1", "$filter": flt})
            if r.status_code != 200:
                continue
            rows = r.json().get("value", [])
            if not rows:
                continue
            print(f"\n✔ {n}  [{flt}] → поля:")
            for k, v in rows[0].items():
                mark = ""
                if "Base64Data" in k and v:
                    try:
                        raw = base64.b64decode(v)
                        mark = f"  <<< {len(raw)} байт, старт {raw[:4]!r}"
                    except Exception:
                        mark = "  <<< (не декодируется)"
                print(f"     {k}: {str(v)[:60]}{mark}")
            break
    print("\nЕсли нигде нет Base64Data с байтами — бинарник по OData не отдаётся, нужен HTTP-сервис в 1С.")


if __name__ == "__main__":
    main()

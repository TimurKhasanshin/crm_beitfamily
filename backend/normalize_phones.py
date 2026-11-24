#!/usr/bin/env python3
"""
normalize_phones.py — разовая чистка телефонов клиентов: убрать дефисы/пробелы и
прочее форматирование, оставив «+» и цифры (как в «Телефоне для поиска» 1С).

Идемпотентно. Запуск (из backend, venv):  python normalize_phones.py
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from database import engine
from models import Client


def norm(v: str | None) -> str | None:
    if not v:
        return v
    v = v.strip()
    digits = re.sub(r"\D", "", v)
    if not digits:
        return None
    return ("+" if v.startswith("+") else "") + digits


def main():
    changed = 0
    with Session(engine) as db:
        for c in db.query(Client).all():
            new_phone = norm(c.phone)
            new_extra = c.phones_extra
            if c.phones_extra:
                parts = [norm(x) for x in c.phones_extra.split(",") if x.strip()]
                new_extra = ", ".join(p for p in parts if p) or None
            if new_phone != c.phone or new_extra != c.phones_extra:
                c.phone = new_phone
                c.phones_extra = new_extra
                changed += 1
        db.commit()
    print(f"✅ Телефоны нормализованы у {changed} клиентов.")


if __name__ == "__main__":
    main()

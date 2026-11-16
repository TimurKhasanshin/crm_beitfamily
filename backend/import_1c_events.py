#!/usr/bin/env python3
"""
import_1c_events.py — перенос Событий из 1С EvErp (Document_Событие) → задачи (tasks).

Событие 1С (звонок/встреча) кладём в Task:
  Тема            → title
  Содержание      → notes (+ тип события)
  НачалоСобытия   → due_date (переносятся и будущие даты)
  Участник(тел.)  → client_id (поиск клиента по телефону)
  Ответственный   → администратор (в CRM 2 агента; ответственный в 1С — Елена)
  Важность        → priority (high/normal/low)
  прошедшее/будущее → is_done (прошедшее = выполнено, будущее = открыто)

Дедуп: Task.source_ref = "event1c:<Ref_Key>" (повторный запуск обновляет, не дублит).

Запуск (из backend, venv активен):  python import_1c_events.py
"""
from __future__ import annotations

import base64
import re
from datetime import datetime

import requests
import urllib3
from urllib.parse import quote
from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Agent, Client, Task

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

if not settings.odata_user or not settings.odata_pass:
    raise SystemExit("Не заданы ODATA_USER / ODATA_PASS в backend/.env")

ENTITY = f"{settings.odata_url}/{quote('Document_Событие')}"
PAGE = 1000


def _auth():
    creds = base64.b64encode(f"{settings.odata_user}:{settings.odata_pass}".encode()).decode()
    return {"Authorization": f"Basic {creds}", "Accept": "application/json"}


def odata_get(params: dict) -> dict:
    r = requests.get(ENTITY, headers=_auth(), params=params, verify=False, timeout=120)
    r.raise_for_status()
    return r.json()


def _dt(v):
    if not v:
        return None
    s = str(v)
    if s.startswith("0001"):
        return None
    try:
        return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def _last9(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    return d[-9:] if len(d) >= 9 else d


def _priority(raw) -> str:
    low = str(raw or "").lower()
    if "высок" in low:
        return "high"
    if "низк" in low:
        return "low"
    return "normal"


def _participant_phone(rec: dict) -> str | None:
    for p in (rec.get("Участники") or []):
        ph = (p.get("КакСвязаться") or "").split(";")[0].strip()
        if ph:
            return ph
    return None


def run_import():
    print("📥 Импорт Событий из 1С EvErp (Document_Событие)…")
    records, skip = [], 0
    while True:
        batch = odata_get({"$format": "json", "$top": PAGE, "$skip": skip}).get("value", [])
        records.extend(batch)
        print(f"  Получено: {len(records)}…")
        if len(batch) < PAGE:
            break
        skip += PAGE
    print(f"✅ Всего событий из 1С: {len(records)}")

    now = datetime.utcnow()
    created = updated = skipped = linked = 0
    with Session(engine) as db:
        admin = (db.query(Agent).filter(Agent.role == "admin").first()
                 or db.query(Agent).first())
        if not admin:
            raise SystemExit("Нет администратора в базе.")

        # индекс клиентов по последним 9 цифрам телефона
        phone_idx = {}
        for c in db.query(Client).filter(Client.phone.isnot(None)).all():
            key = _last9(c.phone)
            if key:
                phone_idx.setdefault(key, c.id)

        # уже импортированные события
        existing = {t.source_ref: t for t in
                    db.query(Task).filter(Task.source_ref.like("event1c:%")).all()}

        for rec in records:
            ref = rec.get("Ref_Key")
            if not ref or rec.get("DeletionMark"):
                skipped += 1
                continue
            src = f"event1c:{ref}"

            title = (rec.get("Тема") or rec.get("ТемаИСодержание")
                     or rec.get("Содержание") or "Событие").strip()[:250]
            due = _dt(rec.get("НачалоСобытия")) or _dt(rec.get("Date"))
            notes_parts = []
            if (rec.get("Содержание") or "").strip():
                notes_parts.append(rec["Содержание"].strip())
            if rec.get("ТипСобытия"):
                notes_parts.append(f"Тип: {rec['ТипСобытия']}")
            notes = "\n".join(notes_parts) or None

            # клиент по телефону участника
            client_id = None
            ph = _participant_phone(rec)
            if ph:
                client_id = phone_idx.get(_last9(ph))
            if client_id:
                linked += 1

            is_done = bool(due and due < now)
            fields = dict(
                title=title,
                notes=notes,
                due_date=due,
                priority=_priority(rec.get("Важность")),
                is_done=is_done,
                client_id=client_id,
                agent_id=admin.id,
            )

            obj = existing.get(src)
            if obj:
                for k, v in fields.items():
                    setattr(obj, k, v)
                updated += 1
            else:
                db.add(Task(source_ref=src, **fields))
                created += 1

        db.commit()
    print(f"✅ События: добавлено {created}, обновлено {updated}, пропущено {skipped}")
    print(f"   привязано к клиентам по телефону: {linked}")


if __name__ == "__main__":
    run_import()

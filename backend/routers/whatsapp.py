"""
whatsapp.py — рассылка сообщений в WhatsApp через Green API.

POST /whatsapp/broadcast  (multipart/form-data):
    text        — текст сообщения (можно с подстановкой имени: {имя} / {name})
    client_ids  — id клиентов через запятую (кого отобрали в списке)
    file        — необязательный файл (картинка/документ) — уйдёт с подписью text

Доступно агенту и админу. Получатели ограничиваются теми клиентами, которых
агент имеет право видеть. Между сообщениями — пауза, чтобы не ловить лимиты.
"""
from __future__ import annotations

import time
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

import green_api
from app_settings import get_settings
from auth import get_current_agent
from database import get_db
from models import Agent, Client
from schemas import BroadcastOut, BroadcastResultItem

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])

MAX_RECIPIENTS = 500
SEND_DELAY_SEC = 1.2          # пауза между сообщениями
MAX_FILE_BYTES = 15 * 1024 * 1024


def _personalize(text: str, client: Client) -> str:
    name = (client.name or client.wa_name or "").strip()
    out = text
    for ph in ("{имя}", "{name}", "{Имя}", "{NAME}"):
        out = out.replace(ph, name)
    return out


@router.post("/broadcast", response_model=BroadcastOut)
def broadcast(
    text: str = Form("", description="Текст сообщения (можно с {имя})"),
    client_ids: str = Form(..., description="id клиентов через запятую"),
    file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    ids = [x.strip() for x in (client_ids or "").split(",") if x.strip()]
    if not ids:
        raise HTTPException(status_code=400, detail="Не выбраны получатели")
    if not text.strip() and file is None:
        raise HTTPException(status_code=400, detail="Пустое сообщение")
    if len(ids) > MAX_RECIPIENTS:
        raise HTTPException(status_code=400, detail=f"Слишком много получателей (> {MAX_RECIPIENTS})")

    cfg = green_api.resolve_config(db)
    if not cfg.configured:
        raise HTTPException(status_code=503, detail="Интеграция с WhatsApp не настроена")

    # читаем файл один раз (общий для всех получателей)
    file_bytes = None
    file_name = None
    if file is not None:
        file_bytes = file.file.read()
        if len(file_bytes) > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail="Файл больше 15 МБ")
        file_name = file.filename or "file"

    # клиенты с учётом видимости агента
    shared = get_settings(db).shared_clients
    privileged = agent.role in ("admin", "manager")
    q = db.query(Client).filter(Client.id.in_(ids))
    if not shared and not privileged:
        q = q.filter(Client.agent_id == agent.id)
    by_id = {c.id: c for c in q.all()}

    results: list[BroadcastResultItem] = []
    sent = failed = skipped = 0
    first = True
    for cid in ids:
        client = by_id.get(cid)
        if not client:
            results.append(BroadcastResultItem(client_id=cid, name="—", ok=False, error="нет доступа/не найден"))
            skipped += 1
            continue
        phone = green_api.normalize_phone(client.phone, cfg.country_code)
        if not phone:
            results.append(BroadcastResultItem(client_id=cid, name=client.name, ok=False, error="нет номера"))
            skipped += 1
            continue
        if not first:
            time.sleep(SEND_DELAY_SEC)
        first = False
        msg = _personalize(text, client)
        try:
            if file_bytes is not None:
                green_api.send_file_by_upload(cfg, phone, file_bytes, file_name, caption=msg)
            else:
                green_api.send_message(cfg, phone, msg)
            results.append(BroadcastResultItem(client_id=cid, name=client.name, phone=phone, ok=True))
            sent += 1
        except green_api.GreenApiError as exc:
            results.append(BroadcastResultItem(client_id=cid, name=client.name, phone=phone, ok=False, error=str(exc)))
            failed += 1

    return BroadcastOut(total=len(ids), sent=sent, failed=failed, skipped=skipped, results=results)

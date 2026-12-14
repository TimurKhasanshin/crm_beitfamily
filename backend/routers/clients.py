import os
import re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

import green_api
import storage
from app_settings import get_settings
from auth import get_current_agent
from database import get_db
from models import Agent, Client
from schemas import ClientCreate, ClientOut, ClientUpdate, WhatsAppRefreshOut

router = APIRouter(prefix="/clients", tags=["clients"])


@router.get("/", response_model=list[ClientOut])
def list_clients(
    client_type: Optional[str] = Query(None, description="buyer | renter | seller"),
    q: Optional[str] = Query(None, description="Free text: name or phone"),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    query = db.query(Client)
    # Клиента видит владелец-агент, админ/менеджер, либо все (если включён общий доступ)
    if not get_settings(db).shared_clients and agent.role not in ("admin", "manager"):
        query = query.filter(Client.agent_id == agent.id)
    if client_type:
        query = query.filter(Client.client_type == client_type)
    clients = query.order_by(Client.created_at.desc()).all()
    # Поиск — в Python, чтобы работал регистронезависимо для кириллицы/иврита
    # (SQLite ilike/lower() регистронезависим только для латиницы).
    if q:
        ql = q.casefold()
        clients = [
            c for c in clients
            if ql in (c.name or "").casefold()
            or ql in (c.phone or "")
            or ql in (c.email or "").casefold()
        ]
    agent_names = {a.id: a.name for a in db.query(Agent).all()}
    result = []
    for c in clients:
        out = ClientOut.model_validate(c)
        out.agent_name = agent_names.get(c.agent_id)
        result.append(out)
    return result


@router.post("/", response_model=ClientOut, status_code=201)
def create_client(
    data: ClientCreate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    client = Client(**data.model_dump(), agent_id=agent.id)
    db.add(client)
    db.commit()
    db.refresh(client)
    return client


@router.get("/{client_id}", response_model=ClientOut)
def get_client(
    client_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    client = db.query(Client).filter(
        Client.id == client_id, Client.agent_id == agent.id
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


@router.patch("/{client_id}", response_model=ClientOut)
def update_client(
    client_id: str,
    data: ClientUpdate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    client = db.query(Client).filter(
        Client.id == client_id, Client.agent_id == agent.id
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(client, field, value)
    db.commit()
    db.refresh(client)
    return client


@router.delete("/{client_id}", status_code=204)
def delete_client(
    client_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    client = db.query(Client).filter(
        Client.id == client_id, Client.agent_id == agent.id
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    db.delete(client)
    db.commit()


# ── Обновление контакта из WhatsApp (Green API) ───────────────────────────────

def _client_for_agent(db: Session, agent: Agent, client_id: str) -> Client:
    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    shared = get_settings(db).shared_clients
    if client.agent_id != agent.id and agent.role not in ("admin", "manager") and not shared:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


def _name_is_placeholder(name: Optional[str]) -> bool:
    """Имени фактически нет: пусто или в поле записан сам номер (нет ни одной буквы)."""
    return not re.search(r"[^\W\d_]", name or "")


def _save_avatar(client_id: str, data: bytes, ext: str) -> str:
    folder = os.path.join(storage.MEDIA_DIR, "avatars")
    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):
        if old.rsplit(".", 1)[0] == client_id:
            os.remove(os.path.join(folder, old))
    with open(os.path.join(folder, f"{client_id}.{ext}"), "wb") as f:
        f.write(data)
    return f"/media/avatars/{client_id}.{ext}?v={int(datetime.utcnow().timestamp())}"


@router.post("/{client_id}/refresh-from-whatsapp", response_model=WhatsAppRefreshOut)
def refresh_from_whatsapp(
    client_id: str,
    overwrite_name: bool = Query(False, description="Заменить имя, даже если оно уже заполнено"),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    """
    Ищет номер клиента в WhatsApp (Green API) и подтягивает имя (ФИО) и фото.
    Имя заменяется, если у клиента его нет (пусто или вместо имени номер),
    либо при overwrite_name=true; найденное имя всегда сохраняется в wa_name.
    """
    client = _client_for_agent(db, agent, client_id)

    cfg = green_api.resolve_config(db)
    phone = green_api.normalize_phone(client.phone, cfg.country_code)
    if not phone:
        raise HTTPException(status_code=400, detail="У клиента нет корректного номера телефона")

    try:
        profile = green_api.fetch_profile(cfg, phone)
    except green_api.GreenApiError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))

    client.wa_checked_at = datetime.utcnow()
    name_updated = avatar_updated = False

    if profile.exists:
        if profile.name:
            client.wa_name = profile.name
            if overwrite_name or _name_is_placeholder(client.name):
                name_updated = client.name != profile.name
                client.name = profile.name
        if profile.avatar:
            client.avatar_url = _save_avatar(client.id, profile.avatar, profile.avatar_ext)
            avatar_updated = True

    db.commit()
    db.refresh(client)
    return WhatsAppRefreshOut(
        exists=profile.exists,
        wa_name=profile.name or None,
        name_updated=name_updated,
        avatar_updated=avatar_updated,
        avatar_hidden=profile.avatar_hidden,
        client=client,
    )

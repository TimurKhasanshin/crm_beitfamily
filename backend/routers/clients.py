from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app_settings import get_settings
from auth import get_current_agent
from database import get_db
from models import Agent, Client
from schemas import ClientCreate, ClientOut, ClientUpdate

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

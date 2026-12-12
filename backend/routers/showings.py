from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app_settings import get_settings
from auth import get_current_agent
from database import get_db
from models import Agent, Client, Interest, Property, Showing
from schemas import ShowingCreate, ShowingOut, ShowingUpdate

router = APIRouter(prefix="/showings", tags=["showings"])

# Ранг статусов интереса — чтобы не понижать (deal > shown/refused > interested)
_INT_RANK = {"interested": 1, "shown": 2, "refused": 2, "deal": 3}


def _upsert_interest(db: Session, client_id, property_id, agent_id, status):
    """Создаёт/повышает интерес «человек↔объект». Не понижает уже достигнутый статус."""
    if not client_id or not property_id:
        return
    it = db.query(Interest).filter(
        Interest.client_id == client_id,
        Interest.property_id == property_id,
    ).first()
    if it:
        if _INT_RANK.get(status, 0) > _INT_RANK.get(it.status, 0):
            it.status = status
    else:
        db.add(Interest(client_id=client_id, property_id=property_id,
                        agent_id=agent_id, status=status))


def _enrich(s: Showing) -> dict:
    """Populate ShowingOut with linked property and client data."""
    d = {c.name: getattr(s, c.name) for c in s.__table__.columns}
    # Property fields
    p = s.property
    d["property_title"]      = p.title      if p else None
    d["property_address"]    = p.address    if p else None
    d["property_address_ru"] = p.address_ru if p else None
    d["property_address_he"] = p.address_he if p else None
    d["property_city"]       = p.city       if p else None
    d["property_city_ru"]    = p.city_ru    if p else None
    d["property_city_he"]    = p.city_he    if p else None
    d["property_rooms"]     = p.rooms      if p else None
    d["property_area_sqm"]  = p.area_sqm   if p else None
    d["property_price"]     = p.price      if p else None
    d["property_deal_type"] = p.deal_type  if p else None
    # Client fields
    c = s.client
    d["client_name"]  = c.name  if c else None
    d["client_phone"] = c.phone if c else None
    return d


@router.get("/week-dots", response_model=dict)
def week_dots(
    week_start: date = Query(..., description="Monday of the week (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    """
    Returns a dict {date_str: count} for the 7 days starting from week_start.
    Used to render indicator dots on the calendar week strip.
    Example response: {"2026-06-23": 4, "2026-06-24": 1, "2026-06-25": 0, ...}
    """
    result = {}
    for i in range(7):
        day = week_start + timedelta(days=i)
        count = db.query(Showing).filter(
            Showing.agent_id == agent.id,
            Showing.scheduled_at >= datetime.combine(day, datetime.min.time()),
            Showing.scheduled_at <= datetime.combine(day, datetime.max.time()),
        ).count()
        result[str(day)] = count
    return result


@router.get("/", response_model=list[ShowingOut])
def list_showings(
    on_date: Optional[date] = Query(None, description="Filter by date (YYYY-MM-DD)"),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    q = db.query(Showing).filter(Showing.agent_id == agent.id)
    if on_date:
        q = q.filter(Showing.scheduled_at >= f"{on_date} 00:00:00",
                     Showing.scheduled_at <= f"{on_date} 23:59:59")
    if status:
        q = q.filter(Showing.status == status)
    showings = q.order_by(Showing.scheduled_at).all()
    return [_enrich(s) for s in showings]


@router.post("/", response_model=ShowingOut, status_code=201)
def create_showing(
    data: ShowingCreate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    # Объект и клиент: при общем доступе (или для админа/менеджера) — любые существующие,
    # иначе только собственные. Согласовано с логикой /properties/ и /clients/.
    s = get_settings(db)
    is_privileged = agent.role in ("admin", "manager")

    # Объект необязателен: показ может быть по объекту партнёра (без нашего объекта).
    if data.property_id:
        prop_q = db.query(Property).filter(Property.id == data.property_id)
        if not s.shared_properties and not is_privileged:
            prop_q = prop_q.filter(Property.agent_id == agent.id)
        prop = prop_q.first()
        if not prop:
            raise HTTPException(status_code=404, detail="Property not found")
    elif not (data.is_partner_object or (data.partner_object or "").strip()):
        raise HTTPException(status_code=422, detail="Нужен объект или объект партнёра")

    client_q = db.query(Client).filter(Client.id == data.client_id)
    if not s.shared_clients and not is_privileged:
        client_q = client_q.filter(Client.agent_id == agent.id)
    client = client_q.first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    showing = Showing(**data.model_dump(), agent_id=agent.id)
    db.add(showing)
    # Назначенный показ = интерес к объекту
    _upsert_interest(db, data.client_id, data.property_id, agent.id, "interested")
    db.commit()
    db.refresh(showing)
    return _enrich(showing)


@router.patch("/{showing_id}", response_model=ShowingOut)
def update_showing(
    showing_id: str,
    data: ShowingUpdate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    showing = db.query(Showing).filter(
        Showing.id == showing_id, Showing.agent_id == agent.id
    ).first()
    if not showing:
        raise HTTPException(status_code=404, detail="Showing not found")
    changes = data.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(showing, field, value)
    # Завершённый показ → интерес «Показан» (без понижения deal/refused)
    if changes.get("status") == "done":
        _upsert_interest(db, showing.client_id, showing.property_id, showing.agent_id, "shown")
    db.commit()
    db.refresh(showing)
    return _enrich(showing)


@router.delete("/{showing_id}", status_code=204)
def delete_showing(
    showing_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    showing = db.query(Showing).filter(
        Showing.id == showing_id, Showing.agent_id == agent.id
    ).first()
    if not showing:
        raise HTTPException(status_code=404, detail="Showing not found")
    db.delete(showing)
    db.commit()

"""
Лиды (обращения) и интересы (человек↔объект).

Видимость:
  • admin / manager — все лиды, редактируют любые;
  • agent — только свои (agent_id == self).
"""
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app_settings import get_settings
from auth import get_current_agent
from database import get_db
from models import Agent, Client, Interest, Lead, LeadComment, Property
from schemas import (
    ClientOut,
    InterestCreate, InterestOut, InterestUpdate,
    LeadCommentCreate, LeadCommentOut, LeadCreate, LeadDetail,
    LeadOut, LeadSummary, LeadUpdate,
)

import re as _re

# Тип заявки → роль клиента
_KIND_TO_ROLE = {"buy": "buyer", "rent_in": "renter", "rent_out": "landlord", "sell": "seller"}


def _digits(s: str) -> str:
    return _re.sub(r"\D", "", s or "")

router = APIRouter(prefix="/leads", tags=["leads"])
interests_router = APIRouter(prefix="/interests", tags=["interests"])


def _is_privileged(agent: Agent) -> bool:
    return agent.role in ("admin", "manager")


def _addr(p: Property | None) -> Optional[str]:
    if not p:
        return None
    return (p.address_he or p.address or p.title or "").strip() or None


def _lead_out(lead: Lead, agent_names: dict) -> LeadOut:
    out = LeadOut.model_validate(lead)
    out.agent_name = agent_names.get(lead.agent_id)
    out.client_name = lead.client.name if lead.client else (lead.name or None)
    out.property_address = _addr(lead.property)
    return out


# ── Лиды ──────────────────────────────────────────────────────────────────────

@router.get("/", response_model=list[LeadOut])
def list_leads(
    status: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    qualification: Optional[str] = Query(None),
    agent_id: Optional[str] = Query(None),
    special: Optional[str] = Query(None, description="unaccepted | overdue"),
    q: Optional[str] = Query(None),
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    query = db.query(Lead)
    if not _is_privileged(agent):
        query = query.filter(Lead.agent_id == agent.id)
    if status:
        query = query.filter(Lead.status == status)
    if source:
        query = query.filter(Lead.source == source)
    if qualification:
        query = query.filter(Lead.qualification == qualification)
    if agent_id:
        query = query.filter(Lead.agent_id == agent_id)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(
            Lead.name.ilike(like), Lead.phone.ilike(like), Lead.email.ilike(like),
        ))

    s = get_settings(db)
    now = datetime.utcnow()
    if special == "unaccepted":
        cutoff = now - timedelta(hours=s.lead_unaccepted_hours)
        query = query.filter(Lead.status == "new", Lead.created_at <= cutoff)
    elif special == "overdue":
        cutoff = now - timedelta(days=s.lead_overdue_days)
        query = query.filter(
            Lead.status.in_(("accepted", "in_progress", "waiting")),
            Lead.last_activity_at <= cutoff,
        )

    leads = query.order_by(Lead.created_at.desc()).limit(limit).all()
    agent_names = {a.id: a.name for a in db.query(Agent).all()}
    return [_lead_out(x, agent_names) for x in leads]


@router.get("/summary", response_model=LeadSummary)
def leads_summary(
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    base = db.query(Lead)
    if not _is_privileged(agent):
        base = base.filter(Lead.agent_id == agent.id)
    s = get_settings(db)
    now = datetime.utcnow()
    total = base.count()
    new = base.filter(Lead.status == "new").count()
    unaccepted = base.filter(
        Lead.status == "new",
        Lead.created_at <= now - timedelta(hours=s.lead_unaccepted_hours),
    ).count()
    overdue = base.filter(
        Lead.status.in_(("accepted", "in_progress", "waiting")),
        Lead.last_activity_at <= now - timedelta(days=s.lead_overdue_days),
    ).count()
    return LeadSummary(total=total, new=new, unaccepted=unaccepted, overdue=overdue)


@router.post("/", response_model=LeadOut, status_code=201)
def create_lead(
    data: LeadCreate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    payload = data.model_dump()
    # Ответственный: явный → у клиента → создатель-агент → никто (назначит админ)
    resp = payload.get("agent_id")
    if not resp and payload.get("client_id"):
        c = db.query(Client).filter(Client.id == payload["client_id"]).first()
        if c and c.agent_id:
            resp = c.agent_id
    if not resp and not _is_privileged(agent):
        resp = agent.id
    payload["agent_id"] = resp

    lead = Lead(**payload, last_activity_at=datetime.utcnow())
    db.add(lead)
    db.commit()
    db.refresh(lead)
    agent_names = {a.id: a.name for a in db.query(Agent).all()}
    return _lead_out(lead, agent_names)


def _get_lead(db: Session, agent: Agent, lead_id: str) -> Lead:
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    if not _is_privileged(agent) and lead.agent_id != agent.id:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


@router.get("/{lead_id}", response_model=LeadDetail)
def get_lead(
    lead_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    lead = _get_lead(db, agent, lead_id)
    agent_names = {a.id: a.name for a in db.query(Agent).all()}
    detail = LeadDetail.model_validate(lead)
    base = _lead_out(lead, agent_names)
    detail.agent_name = base.agent_name
    detail.client_name = base.client_name
    detail.property_address = base.property_address
    detail.comments = [
        LeadCommentOut.model_validate(c).model_copy(update={"agent_name": agent_names.get(c.agent_id)})
        for c in lead.comments
    ]
    return detail


@router.patch("/{lead_id}", response_model=LeadOut)
def update_lead(
    lead_id: str,
    data: LeadUpdate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    lead = _get_lead(db, agent, lead_id)
    changes = data.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(lead, field, value)
    # Любое содержательное изменение — считаем активностью
    if changes:
        lead.last_activity_at = datetime.utcnow()
    db.commit()
    db.refresh(lead)
    agent_names = {a.id: a.name for a in db.query(Agent).all()}
    return _lead_out(lead, agent_names)


@router.post("/{lead_id}/create-client", response_model=ClientOut, status_code=201)
def create_client_from_lead(
    lead_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    """
    Создаёт клиента на основе заявки (имя, телефон, email, роль из типа заявки)
    и привязывает заявку к нему. Если заявка уже привязана — возвращает клиента.
    Дедуп: если клиент с таким телефоном уже есть (видимый агенту) — привязываем к нему.
    """
    lead = _get_lead(db, agent, lead_id)

    # уже привязан
    if lead.client_id:
        existing = db.query(Client).filter(Client.id == lead.client_id).first()
        if existing:
            return existing

    shared = get_settings(db).shared_clients
    privileged = _is_privileged(agent)

    # дедуп по телефону
    client = None
    np = _digits(lead.phone)
    if np:
        q = db.query(Client).filter(Client.phone.isnot(None))
        if not shared and not privileged:
            q = q.filter(Client.agent_id == agent.id)
        for c in q.all():
            if _digits(c.phone) == np:
                client = c
                break

    if client is None:
        role = _KIND_TO_ROLE.get(lead.deal_kind or "", "buyer")
        name = (lead.name or "").strip() or "Клиент с заявки"
        client = Client(
            name=name,
            phone=lead.phone or None,
            email=lead.email or None,
            client_type=role,
            roles=role,
            agent_id=lead.agent_id or agent.id,
        )
        db.add(client)
        db.flush()

    lead.client_id = client.id
    lead.last_activity_at = datetime.utcnow()
    db.commit()
    db.refresh(client)
    return client


@router.delete("/{lead_id}", status_code=204)
def delete_lead(
    lead_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    lead = _get_lead(db, agent, lead_id)
    db.delete(lead)
    db.commit()


@router.post("/{lead_id}/comments", response_model=LeadCommentOut, status_code=201)
def add_comment(
    lead_id: str,
    data: LeadCommentCreate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    lead = _get_lead(db, agent, lead_id)
    c = LeadComment(lead_id=lead.id, agent_id=agent.id, text=data.text)
    db.add(c)
    lead.last_activity_at = datetime.utcnow()
    db.commit()
    db.refresh(c)
    out = LeadCommentOut.model_validate(c)
    out.agent_name = agent.name
    return out


# ── Интересы ──────────────────────────────────────────────────────────────────

def _interest_out(it: Interest) -> InterestOut:
    out = InterestOut.model_validate(it)
    out.client_name = it.client.name if it.client else None
    out.client_phone = it.client.phone if it.client else None
    out.property_address = _addr(it.property)
    return out


@interests_router.get("/", response_model=list[InterestOut])
def list_interests(
    property_id: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    query = db.query(Interest)
    if property_id:
        query = query.filter(Interest.property_id == property_id)
    if client_id:
        query = query.filter(Interest.client_id == client_id)
    rows = query.order_by(Interest.created_at.desc()).all()
    return [_interest_out(x) for x in rows]


@interests_router.post("/", response_model=InterestOut, status_code=201)
def create_interest(
    data: InterestCreate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    # не плодим дубли: один человек ↔ один объект
    existing = db.query(Interest).filter(
        Interest.client_id == data.client_id,
        Interest.property_id == data.property_id,
    ).first()
    if existing:
        if data.status:
            existing.status = data.status
        if data.notes is not None:
            existing.notes = data.notes
        db.commit()
        db.refresh(existing)
        return _interest_out(existing)
    it = Interest(**data.model_dump(), agent_id=agent.id)
    db.add(it)
    db.commit()
    db.refresh(it)
    return _interest_out(it)


@interests_router.patch("/{interest_id}", response_model=InterestOut)
def update_interest(
    interest_id: str,
    data: InterestUpdate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    it = db.query(Interest).filter(Interest.id == interest_id).first()
    if not it:
        raise HTTPException(status_code=404, detail="Interest not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(it, field, value)
    db.commit()
    db.refresh(it)
    return _interest_out(it)


@interests_router.delete("/{interest_id}", status_code=204)
def delete_interest(
    interest_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    it = db.query(Interest).filter(Interest.id == interest_id).first()
    if not it:
        raise HTTPException(status_code=404, detail="Interest not found")
    db.delete(it)
    db.commit()

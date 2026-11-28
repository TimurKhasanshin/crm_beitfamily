"""
Договоры аренды (Lease) — просмотр.
Агент видит свои договоры; админ — все.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app_settings import get_settings
from auth import get_current_agent
from database import get_db
from models import Agent, Client, Lease, Property
from schemas import LeaseCreate, LeaseOut, LeaseUpdate, LeaseView

router = APIRouter(tags=["leases"])


def _require_admin(agent: Agent = Depends(get_current_agent)) -> Agent:
    if agent.role not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Admin access required")
    return agent


def _view(lease: Lease) -> LeaseView:
    base = LeaseOut.model_validate(lease).model_dump()
    return LeaseView(
        **base,
        property_address=lease.property.address_he if lease.property else None,
        property_city=lease.property.city if lease.property else None,
        property_city_ru=lease.property.city_ru if lease.property else None,
        property_city_he=lease.property.city_he if lease.property else None,
        landlord_name=lease.landlord.name if lease.landlord else None,
        landlord_phone=lease.landlord.phone if lease.landlord else None,
        tenant_name=lease.tenant.name if lease.tenant else None,
        tenant_phone=lease.tenant.phone if lease.tenant else None,
    )


def _eager(query):
    return query.options(
        joinedload(Lease.property),
        joinedload(Lease.landlord),
        joinedload(Lease.tenant),
    )


# ── Agent-scoped ──────────────────────────────────────────────────────────────

@router.get("/leases/", response_model=list[LeaseView])
def list_my_leases(
    property_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None, description="active | expired | archived"),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    query = _eager(db.query(Lease).filter(Lease.agent_id == agent.id))
    if property_id:
        query = query.filter(Lease.property_id == property_id)
    if status:
        query = query.filter(Lease.status == status)
    rows = query.order_by(Lease.end_date.desc()).offset(offset).limit(limit).all()
    return [_view(l) for l in rows]


@router.post("/leases/", response_model=LeaseView, status_code=201)
def create_lease(
    data: LeaseCreate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    # Объект: при общем доступе (или для админа/менеджера) — любой существующий,
    # иначе только собственный. Согласовано с логикой /properties/.
    s = get_settings(db)
    is_privileged = agent.role in ("admin", "manager")
    prop_q = db.query(Property).filter(Property.id == data.property_id)
    if not s.shared_properties and not is_privileged:
        prop_q = prop_q.filter(Property.agent_id == agent.id)
    prop = prop_q.first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    # Клиенты (если указаны): аналогично, с учётом shared_clients.
    for cid in (data.landlord_id, data.tenant_id):
        if not cid:
            continue
        cq = db.query(Client).filter(Client.id == cid)
        if not s.shared_clients and not is_privileged:
            cq = cq.filter(Client.agent_id == agent.id)
        if not cq.first():
            raise HTTPException(status_code=404, detail="Client not found")

    lease = Lease(**data.model_dump(exclude={"source_ref"}), agent_id=agent.id)
    db.add(lease)
    db.commit()
    db.refresh(lease)
    return _view(lease)


@router.get("/leases/{lease_id}", response_model=LeaseView)
def get_my_lease(
    lease_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    lease = _get_lease(db, agent, lease_id)
    return _view(lease)


def _get_lease(db: Session, agent: Agent, lease_id: str) -> Lease:
    """Договор по id: админ/менеджер — любой, агент — только свой."""
    q = _eager(db.query(Lease).filter(Lease.id == lease_id))
    if agent.role not in ("admin", "manager"):
        q = q.filter(Lease.agent_id == agent.id)
    lease = q.first()
    if not lease:
        raise HTTPException(status_code=404, detail="Lease not found")
    return lease


@router.patch("/leases/{lease_id}", response_model=LeaseView)
def update_lease(
    lease_id: str,
    data: LeaseUpdate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    lease = _get_lease(db, agent, lease_id)
    s = get_settings(db)
    is_privileged = agent.role in ("admin", "manager")
    changes = data.model_dump(exclude_unset=True)

    # Проверки доступа при смене объекта/сторон (как в create_lease)
    if changes.get("property_id"):
        pq = db.query(Property).filter(Property.id == changes["property_id"])
        if not s.shared_properties and not is_privileged:
            pq = pq.filter(Property.agent_id == agent.id)
        if not pq.first():
            raise HTTPException(status_code=404, detail="Property not found")
    for key in ("landlord_id", "tenant_id"):
        cid = changes.get(key)
        if cid:
            cq = db.query(Client).filter(Client.id == cid)
            if not s.shared_clients and not is_privileged:
                cq = cq.filter(Client.agent_id == agent.id)
            if not cq.first():
                raise HTTPException(status_code=404, detail="Client not found")

    for field, value in changes.items():
        setattr(lease, field, value)
    db.commit()
    db.refresh(lease)
    return _view(lease)


@router.delete("/leases/{lease_id}", status_code=204)
def delete_lease(
    lease_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    lease = _get_lease(db, agent, lease_id)
    db.delete(lease)
    db.commit()


# ── Admin-scoped (все договоры) ───────────────────────────────────────────────

@router.get("/leases-admin/", response_model=list[LeaseView])
def list_all_leases(
    property_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    q: Optional[str] = Query(None, description="Поиск по адресу/имени/телефону"),
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: Agent = Depends(_require_admin),
):
    query = _eager(db.query(Lease))
    if property_id:
        query = query.filter(Lease.property_id == property_id)
    if status:
        query = query.filter(Lease.status == status)
    rows = query.order_by(Lease.end_date.desc()).offset(offset).limit(limit).all()
    views = [_view(l) for l in rows]
    if q:
        ql = q.lower()
        views = [
            v for v in views
            if ql in (v.property_address or "").lower()
            or ql in (v.tenant_name or "").lower()
            or ql in (v.landlord_name or "").lower()
            or ql in (v.tenant_phone or "")
            or ql in (v.landlord_phone or "")
        ]
    return views

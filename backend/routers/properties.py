from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import or_
from sqlalchemy.orm import Session

import photos as photos_mod
from app_settings import get_settings
from auth import get_current_agent
from database import get_db
from models import Agent, Client, Interest, Lease, Property, PropertyPhoto, Showing
from photos import photos_out
from schemas import PhotoOut, PropertyCreate, PropertyOut, PropertyUpdate

router = APIRouter(prefix="/properties", tags=["properties"])

SORT_FIELDS = {
    "created_at": Property.created_at,
    "price":      Property.price,
    "price_asc":  Property.price,
    "rooms":      Property.rooms,
    "area_sqm":   Property.area_sqm,
    "floor":      Property.floor,
}


@router.get("/", response_model=list[PropertyOut])
def list_properties(
    # ── Filters ──────────────────────────────────────────────────────────────
    deal_type: Optional[str] = Query(None, description="sale | rent"),
    city:      Optional[str] = Query(None, description="Exact city name (ilike)"),
    status:    Optional[str] = Query(None, description="active | sold | rented | off_market"),
    # Full-text: city + address + neighborhood
    q: Optional[str] = Query(None, description="Free text: city, street, neighborhood"),
    # Property details
    rooms_min:     Optional[float] = Query(None, description="Min rooms (включительно, дробное)"),
    rooms_max:     Optional[float] = Query(None, description="Max rooms (включительно, дробное)"),
    price_min:     Optional[float] = Query(None, description="Min price (ILS)"),
    price_max:     Optional[float] = Query(None, description="Max price (ILS)"),
    area_min:      Optional[float] = Query(None, description="Min area m²"),
    area_max:      Optional[float] = Query(None, description="Max area m²"),
    floor_min:     Optional[int]   = Query(None, description="Min floor"),
    floor_max:     Optional[int]   = Query(None, description="Max floor"),
    property_type: Optional[str]   = Query(None, description="apartment | duplex | garden_apt | penthouse…"),
    # Features
    has_elevator: Optional[bool] = Query(None),
    has_parking:  Optional[bool] = Query(None),
    has_storage:  Optional[bool] = Query(None),
    has_mamad:    Optional[bool] = Query(None),
    has_balcony:  Optional[bool] = Query(None),
    has_garden:   Optional[bool] = Query(None),
    is_exclusive: Optional[bool] = Query(None),
    # Sorting
    sort_by:  str = Query("created_at", description="created_at | price | price_asc | rooms | area_sqm | floor"),
    # Фильтр по дате окончания договора аренды (ISO YYYY-MM-DD)
    lease_end_from: Optional[str] = Query(None, description="Договор аренды заканчивается не раньше (YYYY-MM-DD)"),
    lease_end_to:   Optional[str] = Query(None, description="Договор аренды заканчивается не позже (YYYY-MM-DD)"),
    # Pagination
    owner_id: Optional[str] = Query(None, description="Объекты конкретного владельца (клиента)"),
    limit:  int = Query(500, ge=1, le=2000),
    offset: int = Query(0,   ge=0),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    # Видимость объектов: общий фонд (настройка) или только свои.
    # Если запрошены объекты конкретного владельца — показываем их все (портфель клиента).
    query = db.query(Property)
    if owner_id:
        query = query.filter(Property.owner_id == owner_id)
    elif not get_settings(db).shared_properties and agent.role not in ("admin", "manager"):
        query = query.filter(Property.agent_id == agent.id)

    # ── Exact / enum filters ──────────────────────────────────────────────────
    if deal_type:
        query = query.filter(Property.deal_type == deal_type)
    if status:
        query = query.filter(Property.status == status)
    if property_type:
        query = query.filter(Property.property_type == property_type)
    if city:
        query = query.filter(Property.city.ilike(f"%{city}%"))

    # ── Full-text search (адрес/город/район на всех языках) ───────────────────
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Property.city.ilike(like),
                Property.city_ru.ilike(like),
                Property.city_he.ilike(like),
                Property.address.ilike(like),
                Property.address_ru.ilike(like),
                Property.address_he.ilike(like),
                Property.neighborhood.ilike(like),
            )
        )

    # ── Range filters ─────────────────────────────────────────────────────────
    if rooms_min is not None:
        query = query.filter(Property.rooms >= rooms_min)
    if rooms_max is not None:
        query = query.filter(Property.rooms <= rooms_max)
    if price_min is not None:
        query = query.filter(Property.price >= price_min)
    if price_max is not None:
        query = query.filter(Property.price <= price_max)
    if area_min is not None:
        query = query.filter(Property.area_sqm >= area_min)
    if area_max is not None:
        query = query.filter(Property.area_sqm <= area_max)
    if floor_min is not None:
        query = query.filter(Property.floor >= floor_min)
    if floor_max is not None:
        query = query.filter(Property.floor <= floor_max)

    # ── Boolean feature filters ───────────────────────────────────────────────
    if has_elevator is not None:
        query = query.filter(Property.has_elevator == has_elevator)
    if has_parking is not None:
        query = query.filter(Property.has_parking == has_parking)
    if has_storage is not None:
        query = query.filter(Property.has_storage == has_storage)
    if has_mamad is not None:
        query = query.filter(Property.has_mamad == has_mamad)
    if has_balcony is not None:
        query = query.filter(Property.has_balcony == has_balcony)
    if has_garden is not None:
        query = query.filter(Property.has_garden == has_garden)
    if is_exclusive is not None:
        query = query.filter(Property.is_exclusive == is_exclusive)

    # ── Фильтр по дате окончания договора аренды ───────────────────────────────
    if lease_end_from or lease_end_to:
        sub = db.query(Lease.property_id).filter(Lease.end_date.isnot(None))
        if lease_end_from:
            sub = sub.filter(Lease.end_date >= lease_end_from)
        if lease_end_to:
            sub = sub.filter(Lease.end_date <= lease_end_to)
        query = query.filter(Property.id.in_(sub))

    # ── Sorting ───────────────────────────────────────────────────────────────
    sort_col = SORT_FIELDS.get(sort_by, Property.created_at)
    if sort_by == "price_asc":
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())

    # ── Pagination ────────────────────────────────────────────────────────────
    return query.offset(offset).limit(limit).all()


@router.post("/", response_model=PropertyOut, status_code=201)
def create_property(
    data: PropertyCreate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    dump = data.model_dump()
    # calculate price per sqm
    if dump.get("area_sqm") and dump["area_sqm"] > 0:
        dump["price_per_sqm"] = round(dump["price"] / dump["area_sqm"], 2)
    prop = Property(**dump, agent_id=agent.id)
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return prop


@router.get("/by-guid/{guid}", response_model=PropertyOut)
def get_property_by_guid(
    guid: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    """Получить объект по GUID из evERP."""
    prop = db.query(Property).filter(
        Property.guid_1c == guid,
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property with this GUID not found")
    return prop


@router.get("/{property_id}", response_model=PropertyOut)
def get_property(
    property_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    prop = db.query(Property).filter(
        Property.id == property_id
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    if (not get_settings(db).shared_properties
            and agent.role not in ("admin", "manager")
            and prop.agent_id != agent.id):
        raise HTTPException(status_code=404, detail="Property not found")
    return _agent_prop_out(prop)


def _agent_prop_out(prop: Property) -> PropertyOut:
    out = PropertyOut.model_validate(prop)
    if prop.agent:
        out.agent_name = prop.agent.name
        out.agent_phone = prop.agent.phone
        out.agent_company = prop.agent.company
    out.photos = [PhotoOut(**d) for d in photos_out(prop)]
    return out


def _agent_can_edit(prop: Property, agent: Agent, db: Session) -> bool:
    return (
        agent.role in ("admin", "manager")
        or prop.agent_id == agent.id
        or get_settings(db).shared_properties
    )


@router.post("/{property_id}/photos", response_model=PropertyOut)
async def upload_agent_photos(
    property_id: str,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    """Агент добавляет фото (в т.ч. с камеры телефона). Без флага выгрузки на сайт."""
    prop = db.get(Property, property_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    if not _agent_can_edit(prop, agent, db):
        raise HTTPException(status_code=403, detail="Not allowed")
    for f in files:
        data = await f.read()
        if not data:
            continue
        photos_mod.add_uploaded_photo(db, prop, data, source="agent", is_site=False)
    photos_mod.recompute_property_photos(prop)
    db.commit()
    db.refresh(prop)
    return _agent_prop_out(prop)


@router.delete("/{property_id}/photos/{photo_id}", response_model=PropertyOut)
def delete_agent_photo(
    property_id: str,
    photo_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    prop = db.get(Property, property_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    if not _agent_can_edit(prop, agent, db):
        raise HTTPException(status_code=403, detail="Not allowed")
    photo = db.get(PropertyPhoto, photo_id)
    if not photo or photo.property_id != property_id:
        raise HTTPException(status_code=404, detail="Photo not found")
    was_main = photo.is_main
    photos_mod.delete_photo(db, photo)
    db.flush()
    remaining = sorted(prop.photos, key=lambda p: p.sort_order or 0)
    if was_main and remaining and not any(p.is_main for p in remaining):
        remaining[0].is_main = True
    photos_mod.recompute_property_photos(prop)
    db.commit()
    db.refresh(prop)
    return _agent_prop_out(prop)


@router.patch("/{property_id}", response_model=PropertyOut)
def update_property(
    property_id: str,
    data: PropertyUpdate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    prop = db.query(Property).filter(
        Property.id == property_id, Property.agent_id == agent.id
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(prop, field, value)
    # recalculate price_per_sqm if price or area changed
    if prop.area_sqm and prop.area_sqm > 0:
        prop.price_per_sqm = round(prop.price / prop.area_sqm, 2)
    db.commit()
    db.refresh(prop)
    return prop


@router.delete("/{property_id}", status_code=204)
def delete_property(
    property_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    prop = db.query(Property).filter(
        Property.id == property_id, Property.agent_id == agent.id
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    db.delete(prop)
    db.commit()


def _d10(v) -> Optional[str]:
    """Нормализует дату (строку ISO или datetime) к 'YYYY-MM-DD' для сортировки/вывода."""
    if not v:
        return None
    s = str(v)
    if s.startswith("0001"):
        return None
    return s[:10]


@router.get("/{property_id}/history")
def property_history(
    property_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    """
    История объекта по данным базы: кто снимал (договоры аренды), кому показывали,
    кто интересовался/купил (интересы). Объекты общие — историю видит любой агент.
    Возвращает единую ленту событий, отсортированную по дате (новые сверху).
    """
    prop = db.query(Property).filter(Property.id == property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")

    events = []

    # Договоры аренды
    for l in db.query(Lease).filter(Lease.property_id == property_id).all():
        tenant = db.query(Client).filter(Client.id == l.tenant_id).first() if l.tenant_id else None
        landlord = db.query(Client).filter(Client.id == l.landlord_id).first() if l.landlord_id else None
        period = " — ".join([x for x in [_d10(l.move_in_date), _d10(l.end_date)] if x])
        events.append({
            "kind": "lease",
            "date": _d10(l.move_in_date) or _d10(l.contract_date) or _d10(l.created_at),
            "person": tenant.name if tenant else None,
            "person_phone": tenant.phone if tenant else None,
            "counterparty": landlord.name if landlord else None,
            "status": l.status,
            "detail": period or None,
            "rent_price": l.rent_price,
        })

    # Показы
    for s in db.query(Showing).filter(Showing.property_id == property_id).all():
        cli = db.query(Client).filter(Client.id == s.client_id).first() if s.client_id else None
        events.append({
            "kind": "showing",
            "date": _d10(s.scheduled_at),
            "person": cli.name if cli else None,
            "person_phone": cli.phone if cli else None,
            "counterparty": None,
            "status": s.status,
            "detail": None,
            "rent_price": None,
        })

    # Интересы (в т.ч. сделки)
    for it in db.query(Interest).filter(Interest.property_id == property_id).all():
        cli = db.query(Client).filter(Client.id == it.client_id).first() if it.client_id else None
        events.append({
            "kind": "interest",
            "date": _d10(it.created_at),
            "person": cli.name if cli else None,
            "person_phone": cli.phone if cli else None,
            "counterparty": None,
            "status": it.status,
            "detail": it.notes or None,
            "rent_price": None,
        })

    events.sort(key=lambda e: e["date"] or "", reverse=True)
    owner = db.query(Client).filter(Client.id == prop.owner_id).first() if prop.owner_id else None
    return {
        "owner_name": owner.name if owner else None,
        "owner_phone": owner.phone if owner else None,
        "events": events,
    }

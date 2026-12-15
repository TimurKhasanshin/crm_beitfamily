"""
Admin endpoints — управление агентами и объектами без фильтрации по agent_id.
Доступны только пользователям с role='admin'.
"""
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

import photos as photos_mod
from auth import get_current_agent, hash_password
from database import get_db
from models import Agent, Client, Interest, Lead, Lease, Property, PropertyPhoto, Showing, Task
from schemas import (
    AgentAdminUpdate, AgentCreate, AgentOut,
    ClientAdminCreate, ClientAdminUpdate, ClientOut,
    PhotoOut, PhotoPatch,
    PropertyCreate, PropertyOut, PropertyUpdate,
)
from photos import photos_out
from config import settings
from push_to_site import SiteClient, SiteError, publish_one_property, site_link
from yad2_import import Yad2Error, parse_yad2, parse_yad2_html


def _prop_out(prop: Property) -> PropertyOut:
    """PropertyOut + имя/телефон владельца (клиента) + фото."""
    out = PropertyOut.model_validate(prop)
    if prop.owner:
        out.owner_name = prop.owner.name
        out.owner_phone = prop.owner.phone
    out.photos = [PhotoOut(**d) for d in photos_out(prop)]
    return out


def _client_out(c: Client, agent_names: dict) -> ClientOut:
    out = ClientOut.model_validate(c)
    out.agent_name = agent_names.get(c.agent_id)
    if not out.roles:                 # старые клиенты без ролей → берём основную
        out.roles = c.client_type
    return out

router = APIRouter(tags=["admin"])


# ── Auth guard ────────────────────────────────────────────────────────────────

def require_admin(agent: Agent = Depends(get_current_agent)) -> Agent:
    if agent.role not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Admin access required")
    return agent


# ── AGENTS ────────────────────────────────────────────────────────────────────

@router.get("/agents-admin/", response_model=list[AgentOut])
def list_agents(
    q: Optional[str] = Query(None, description="Search by name, email, phone"),
    role: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    query = db.query(Agent)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(Agent.name.ilike(like), Agent.email.ilike(like), Agent.phone.ilike(like))
        )
    if role:
        query = query.filter(Agent.role == role)
    if is_active is not None:
        query = query.filter(Agent.is_active == is_active)
    return query.order_by(Agent.created_at.desc()).all()


@router.post("/agents-admin/", response_model=AgentOut, status_code=201)
def create_agent(
    data: AgentCreate,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    if db.query(Agent).filter(Agent.email == data.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    agent = Agent(
        name=data.name,
        email=data.email,
        phone=data.phone,
        company=data.company,
        role=data.role,
        experience_years=data.experience_years,
        avatar_url=data.avatar_url,
        hashed_password=hash_password(data.password),
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


@router.get("/agents-admin/{agent_id}", response_model=AgentOut)
def get_agent(
    agent_id: str,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    agent = db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


@router.patch("/agents-admin/{agent_id}", response_model=AgentOut)
def update_agent(
    agent_id: str,
    data: AgentAdminUpdate,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    agent = db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    payload = data.model_dump(exclude_unset=True)

    # Смена email — нормализуем и проверяем уникальность
    if "email" in payload and payload["email"]:
        new_email = payload["email"].strip().lower()
        existing = db.query(Agent).filter(Agent.email == new_email).first()
        if existing and existing.id != agent.id:
            raise HTTPException(status_code=400, detail="Email already registered")
        payload["email"] = new_email

    for field, value in payload.items():
        setattr(agent, field, value)
    db.commit()
    db.refresh(agent)
    return agent


@router.delete("/agents-admin/{agent_id}", status_code=204)
def delete_agent(
    agent_id: str,
    db: Session = Depends(get_db),
    current: Agent = Depends(require_admin),
):
    if agent_id == current.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    agent = db.get(Agent, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    db.delete(agent)
    db.commit()


# ── PROPERTIES ────────────────────────────────────────────────────────────────

@router.get("/properties-admin/by-guid/{guid}", response_model=PropertyOut)
def get_property_by_guid_admin(
    guid: str,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    """Получить объект по GUID из evERP (admin, без фильтрации по агенту)."""
    prop = db.query(Property).filter(Property.guid_1c == guid).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property with this GUID not found")
    return _prop_out(prop)


@router.get("/properties-admin/", response_model=list[PropertyOut])
def list_all_properties(
    q: Optional[str] = Query(None, description="Search by address, city, neighborhood"),
    deal_type:     Optional[str]  = Query(None),
    status:        Optional[str]  = Query(None),
    agent_id:      Optional[str]  = Query(None),
    lease_end_from: Optional[str] = Query(None, description="Договор аренды заканчивается не раньше (YYYY-MM-DD)"),
    lease_end_to:   Optional[str] = Query(None, description="Договор аренды заканчивается не позже (YYYY-MM-DD)"),
    limit:  int = Query(1000, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    query = db.query(Property).options(joinedload(Property.owner))
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Property.address.ilike(like),
                Property.address_ru.ilike(like),
                Property.address_he.ilike(like),
                Property.city.ilike(like),
                Property.city_ru.ilike(like),
                Property.city_he.ilike(like),
                Property.neighborhood.ilike(like),
            )
        )
    if deal_type: query = query.filter(Property.deal_type == deal_type)
    if status:    query = query.filter(Property.status == status)
    if agent_id:  query = query.filter(Property.agent_id == agent_id)
    if lease_end_from or lease_end_to:
        sub = db.query(Lease.property_id).filter(Lease.end_date.isnot(None))
        if lease_end_from:
            sub = sub.filter(Lease.end_date >= lease_end_from)
        if lease_end_to:
            sub = sub.filter(Lease.end_date <= lease_end_to)
        query = query.filter(Property.id.in_(sub))
    rows = query.order_by(Property.created_at.desc()).offset(offset).limit(limit).all()
    return [_prop_out(p) for p in rows]


@router.post("/properties-admin/", response_model=PropertyOut, status_code=201)
def create_property_admin(
    data: PropertyCreate,
    db: Session = Depends(get_db),
    current: Agent = Depends(require_admin),
):
    dump = data.model_dump()
    agent_id = dump.pop("agent_id", None) or current.id
    if dump.get("area_sqm") and dump["area_sqm"] > 0:
        dump["price_per_sqm"] = round(dump["price"] / dump["area_sqm"], 2)
    prop = Property(**dump, agent_id=agent_id)
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return _prop_out(prop)


class Yad2ImportIn(BaseModel):
    url: str
    owner_id: Optional[str] = None


@router.post("/properties-admin/import-yad2", response_model=PropertyOut, status_code=201)
def import_property_from_yad2(
    payload: Yad2ImportIn,
    db: Session = Depends(get_db),
    current: Agent = Depends(require_admin),
):
    """Импорт объекта по ссылке Yad2: парсит страницу и создаёт черновик объекта."""
    try:
        dump = parse_yad2(payload.url)
    except Yad2Error as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Ошибка импорта: {exc}")

    if dump.get("area_sqm") and dump.get("price") and dump["area_sqm"] > 0:
        dump["price_per_sqm"] = round(dump["price"] / dump["area_sqm"], 2)
    # Владелец (если выбран в модалке импорта)
    if payload.owner_id:
        dump["owner_id"] = payload.owner_id
    prop = Property(**dump, agent_id=current.id)
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return _prop_out(prop)


class Yad2HtmlIn(BaseModel):
    html: str
    source_url: Optional[str] = None
    owner_id: Optional[str] = None


@router.post("/properties-admin/import-yad2-html", response_model=PropertyOut, status_code=201)
def import_property_from_yad2_html(
    payload: Yad2HtmlIn,
    db: Session = Depends(get_db),
    current: Agent = Depends(require_admin),
):
    """Импорт объекта из HTML страницы Yad2, снятого в браузере (букмарклет) —
    обходит анти-бот PerimeterX, т.к. страница уже отрендерена в браузере."""
    try:
        dump = parse_yad2_html(payload.html, payload.source_url or "")
    except Yad2Error as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Ошибка разбора: {exc}")

    if dump.get("area_sqm") and dump.get("price") and dump["area_sqm"] > 0:
        dump["price_per_sqm"] = round(dump["price"] / dump["area_sqm"], 2)
    if payload.owner_id:
        dump["owner_id"] = payload.owner_id
    prop = Property(**dump, agent_id=current.id)
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return _prop_out(prop)


@router.get("/properties-admin/{property_id}", response_model=PropertyOut)
def get_property_admin(
    property_id: str,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    prop = db.get(Property, property_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    return _prop_out(prop)


@router.patch("/properties-admin/{property_id}", response_model=PropertyOut)
def update_property_admin(
    property_id: str,
    data: PropertyUpdate,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    prop = db.get(Property, property_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(prop, field, value)
    if prop.area_sqm and prop.area_sqm > 0:
        prop.price_per_sqm = round(prop.price / prop.area_sqm, 2)
    db.commit()
    db.refresh(prop)
    return _prop_out(prop)


@router.delete("/properties-admin/{property_id}", status_code=204)
def delete_property_admin(
    property_id: str,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    prop = db.get(Property, property_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    db.delete(prop)
    db.commit()


# ── Фото объекта (файлы у нас) ────────────────────────────────────────────────

class PhotoUrlIn(BaseModel):
    url: str
    is_site: bool = True


@router.post("/properties-admin/{property_id}/photos", response_model=PropertyOut)
async def upload_property_photos(
    property_id: str,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    """Загрузить фото файлами (сжимаются на сервере). Из админки — по умолчанию на сайт."""
    prop = db.get(Property, property_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    for f in files:
        data = await f.read()
        if not data:
            continue
        photos_mod.add_uploaded_photo(db, prop, data, source="admin", is_site=True)
    photos_mod.recompute_property_photos(prop)
    db.commit()
    db.refresh(prop)
    return _prop_out(prop)


@router.post("/properties-admin/{property_id}/photos/url", response_model=PropertyOut)
def add_property_photo_url(
    property_id: str,
    payload: PhotoUrlIn,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    """Добавить фото по внешней ссылке (без загрузки файла)."""
    prop = db.get(Property, property_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    if payload.url.strip():
        photos_mod.add_url_photo(db, prop, payload.url, source="admin", is_site=payload.is_site)
    photos_mod.recompute_property_photos(prop)
    db.commit()
    db.refresh(prop)
    return _prop_out(prop)


@router.patch("/properties-admin/photos/{photo_id}", response_model=PropertyOut)
def patch_property_photo(
    photo_id: str,
    data: PhotoPatch,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    """Изменить флаги фото: на сайт / главная / порядок."""
    photo = db.get(PropertyPhoto, photo_id)
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")
    prop = photo.property
    if data.is_main is True:
        for p in prop.photos:
            p.is_main = (p.id == photo_id)
    if data.is_site is not None:
        photo.is_site = data.is_site
    if data.sort_order is not None:
        photo.sort_order = data.sort_order
    photos_mod.recompute_property_photos(prop)
    db.commit()
    db.refresh(prop)
    return _prop_out(prop)


@router.delete("/properties-admin/photos/{photo_id}", response_model=PropertyOut)
def delete_property_photo(
    photo_id: str,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    photo = db.get(PropertyPhoto, photo_id)
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")
    prop = photo.property
    was_main = photo.is_main
    photos_mod.delete_photo(db, photo)
    db.flush()
    remaining = sorted(prop.photos, key=lambda p: p.sort_order or 0)
    if was_main and remaining and not any(p.is_main for p in remaining):
        remaining[0].is_main = True
    photos_mod.recompute_property_photos(prop)
    db.commit()
    db.refresh(prop)
    return _prop_out(prop)


# ── Справочник удобств сайта (для мультиселекта в карточке) ───────────────────

@router.get("/properties-admin/site-amenities")
def list_site_amenities(_: Agent = Depends(require_admin)):
    """Список удобств с сайта beitfamily.co.il: [{id, name_ru, name_he, name_en}]."""
    client = SiteClient(settings.site_api_base, settings.site_api_user, settings.site_api_pass)
    try:
        client.login()
        rows = client.list_amenities()
    except SiteError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return [
        {"id": r.get("id"), "name_ru": r.get("name_ru"),
         "name_he": r.get("name_he"), "name_en": r.get("name_en")}
        for r in rows if r.get("id") is not None
    ]


# ── Публикация объекта на сайт beitfamily.co.il ───────────────────────────────

@router.post("/properties-admin/{property_id}/publish-to-site")
def publish_property_to_site(
    property_id: str,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    """Опубликовать/обновить объект на сайте через API и вернуть ссылку."""
    prop = db.get(Property, property_id)
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    prop.publish_site = True
    try:
        res = publish_one_property(db, prop)
    except SiteError as e:
        raise HTTPException(status_code=400, detail=str(e))
    ext = res["external_id"]
    return {
        "ok": True, "action": res["action"], "external_id": ext, "link": site_link(ext),
        "photos_ok": res["photos_ok"], "photos_total": res["photos_total"],
    }


# ── Клиенты (admin — все, без фильтра по агенту) ──────────────────────────────

@router.get("/clients-admin/", response_model=list[ClientOut])
def list_clients_admin(
    q: Optional[str] = Query(None, description="Поиск по имени/телефону/email"),
    client_type: Optional[str] = Query(None, description="buyer | renter | seller"),
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    query = db.query(Client)
    if client_type:
        query = query.filter(or_(
            Client.client_type == client_type,
            Client.roles.like(f"%{client_type}%"),
        ))
    clients = query.order_by(Client.created_at.desc()).all()
    if q:
        ql = q.casefold()
        clients = [c for c in clients
                   if ql in (c.name or "").casefold()
                   or ql in (c.phone or "")
                   or ql in (c.email or "").casefold()]
    agent_names = {a.id: a.name for a in db.query(Agent).all()}
    return [_client_out(c, agent_names) for c in clients]


@router.post("/clients-admin/", response_model=ClientOut, status_code=201)
def create_client_admin(
    data: ClientAdminCreate,
    db: Session = Depends(get_db),
    current: Agent = Depends(require_admin),
):
    payload = data.model_dump()
    agent_id = payload.pop("agent_id", None) or current.id
    c = Client(**payload, agent_id=agent_id)
    db.add(c)
    db.commit()
    db.refresh(c)
    return _client_out(c, {a.id: a.name for a in db.query(Agent).all()})


@router.get("/clients-admin/{client_id}", response_model=ClientOut)
def get_client_admin(
    client_id: str,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    c = db.get(Client, client_id)
    if not c:
        raise HTTPException(status_code=404, detail="Client not found")
    return _client_out(c, {a.id: a.name for a in db.query(Agent).all()})


@router.patch("/clients-admin/{client_id}", response_model=ClientOut)
def update_client_admin(
    client_id: str,
    data: ClientAdminUpdate,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    c = db.get(Client, client_id)
    if not c:
        raise HTTPException(status_code=404, detail="Client not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(c, field, value)
    db.commit()
    db.refresh(c)
    return _client_out(c, {a.id: a.name for a in db.query(Agent).all()})


@router.delete("/clients-admin/{client_id}", status_code=204)
def delete_client_admin(
    client_id: str,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin),
):
    c = db.get(Client, client_id)
    if not c:
        raise HTTPException(status_code=404, detail="Client not found")
    cid = c.id
    db.query(Property).filter(Property.owner_id == cid).update({"owner_id": None})
    db.query(Lease).filter(Lease.landlord_id == cid).update({"landlord_id": None})
    db.query(Lease).filter(Lease.tenant_id == cid).update({"tenant_id": None})
    db.query(Lead).filter(Lead.client_id == cid).update({"client_id": None})
    db.query(Task).filter(Task.client_id == cid).update({"client_id": None})
    db.query(Interest).filter(Interest.client_id == cid).delete()
    db.query(Showing).filter(Showing.client_id == cid).delete()
    db.delete(c)
    db.commit()

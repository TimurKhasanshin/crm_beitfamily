"""
feed.py — публичные фиды для внешних каталогов.

Facebook/Meta «Home Listings» (каталог недвижимости):
  GET /feed/facebook-homelistings.csv — CSV-фид всех активных объектов с фото.
  GET /listing/{id}                   — публичная страница-лендинг объекта
                                        (Meta требует рабочий url и изображения).

Фид добавляется в Meta Commerce Manager как источник данных (Data Feed) по ссылке
https://crm.beitfamily.co.il/feed/facebook-homelistings.csv с расписанием обновления.
Эндпоинты публичные (без авторизации) — их читает краулер Meta.
"""
import csv
import io
import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from database import get_db
from models import Property

router = APIRouter(tags=["feed"])

MAX_IMAGES = 10
IMAGE_COLS = [f"image[{i}].url" for i in range(MAX_IMAGES)]

# our property_type → Meta Home Listings property_type
_PTYPE = {
    "apartment": "apartment", "studio": "apartment", "penthouse": "apartment",
    "rooftop": "apartment", "garden_apt": "apartment", "duplex": "townhouse",
    "cottage": "house", "villa": "house", "commercial": "other",
}


def _photos(p: Property):
    """Только абсолютные http(s) изображения (Meta не принимает относительные/битые)."""
    out = []
    for u in (p.photo_urls or "").split(","):
        u = u.strip()
        if u.lower().startswith(("http://", "https://")):
            out.append(u)
    return out


def _feed_ready(p: Property) -> bool:
    """Годен ли объект для выгрузки: активен, маркетинг включён, цена > 0, есть фото."""
    return bool(p.price and p.price > 0 and _photos(p))


def _safe_desc(p: Property) -> str:
    """Безопасное публичное описание из характеристик (без внутренних заметок/контактов)."""
    deal = "Продажа" if p.deal_type == "sale" else "Аренда"
    parts = [deal]
    if p.rooms is not None:
        parts.append(f"{p.rooms} комн.")
    if p.area_sqm:
        parts.append(f"{int(p.area_sqm)} м²")
    if p.floor:
        parts.append(f"этаж {p.floor}" + (f"/{p.total_floors}" if p.total_floors else ""))
    city = (p.city_he or p.city or "").strip()
    if city:
        parts.append(city)
    feats = []
    if p.has_elevator: feats.append("лифт")
    if p.has_parking: feats.append("парковка")
    if p.has_balcony: feats.append("балкон")
    if p.has_mamad: feats.append("мамад")
    if p.has_ac: feats.append("кондиционер")
    if p.has_storage: feats.append("махсан")
    text = " · ".join(parts)
    if feats:
        text += ". " + ", ".join(feats)
    return text


def _strip_html(s: str) -> str:
    """HTML (из визуального редактора) → чистый текст."""
    s = re.sub(r"<br\s*/?>", " ", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", s).strip()


def _ltr_nums(s: str) -> str:
    """
    Изолирует числовые группы как LTR, чтобы в RTL-тексте (иврит) цифры
    не переворачивались (2 800 000 вместо 000 800 2). Оборачивает каждую
    группу цифр в Unicode-изоляты LRI…PDI (U+2066…U+2069).
    """
    if not s:
        return s
    return re.sub(
        r"\d[\d.,  ]*\d|\d",
        lambda m: "⁦" + m.group(0) + "⁩",
        s,
    )


def _price_ils(p: Property) -> int:
    """Цена в шекелях: site_price_ils, иначе основная цена (всегда трактуем как ₪)."""
    for v in (getattr(p, "site_price_ils", None), p.price):
        try:
            n = int(v or 0)
        except (TypeError, ValueError):
            n = 0
        if n:
            return n
    return 0


def _title_he(p: Property) -> str:
    addr = ", ".join([x for x in [(p.address_he or p.address), (p.city_he or p.city)] if x])
    return _ltr_nums((getattr(p, "site_name_he", None) or p.title or addr or "נכס").strip())


def _desc_he(p: Property) -> str:
    """Публичное описание на иврите: site_desc_he, иначе из характеристик."""
    sd = getattr(p, "site_desc_he", None)
    if sd and _strip_html(sd):
        return _ltr_nums(_strip_html(sd))
    deal = "מכירה" if p.deal_type == "sale" else "השכרה"
    parts = [deal]
    if p.rooms is not None:
        parts.append(f"{p.rooms} חדרים")
    if p.area_sqm:
        parts.append(f'{int(p.area_sqm)} מ"ר')
    if p.floor:
        parts.append(f"קומה {p.floor}" + (f"/{p.total_floors}" if p.total_floors else ""))
    city = (p.city_he or p.city or "").strip()
    if city:
        parts.append(city)
    feats = []
    if p.has_elevator: feats.append("מעלית")
    if p.has_parking: feats.append("חניה")
    if p.has_balcony: feats.append("מרפסת")
    if p.has_mamad: feats.append('ממ"ד')
    if p.has_ac: feats.append("מיזוג")
    if p.has_storage: feats.append("מחסן")
    text = " · ".join(parts)
    if feats:
        text += ". " + ", ".join(feats)
    return _ltr_nums(text)


def _availability(p: Property) -> str:
    if p.status == "sold":
        return "sold"
    if p.status == "rented":
        return "rented"
    return "for_sale" if p.deal_type == "sale" else "for_rent"


def _absolute(request: Request, path: str) -> str:
    base = str(request.base_url).rstrip("/")
    return f"{base}{path}"


@router.get("/feed/facebook-homelistings.csv")
def facebook_home_listings(request: Request, db: Session = Depends(get_db)):
    """CSV-фид Home Listings для Meta Commerce Manager."""
    headers = [
        "home_listing_id", "name", "description", "availability", "address",
        "latitude", "longitude", "url", "price", "currency",
        "property_type", "listing_type", "num_beds", "num_baths",
        "area_size", "area_unit",
    ] + IMAGE_COLS

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)

    rows = db.query(Property).filter(
        Property.status == "active",
        Property.marketing_active == True,      # noqa: E712
        Property.publish_facebook == True,      # noqa: E712
    ).all()
    count = 0
    for p in rows:
        if not _feed_ready(p):
            continue  # нет фото или цена ≤ 0 — Meta забракует
        photos = _photos(p)
        addr = json.dumps({
            "addr1": (p.address_he or p.address or "").strip() or "—",
            "city": (p.city_he or p.city or "").strip() or "—",
            "region": (p.neighborhood or "").strip() or (p.city or ""),
            "country": "IL",
            "postal_code": "",
        }, ensure_ascii=False)

        listing_type = "for_sale_by_agent" if p.deal_type == "sale" else "for_rent_by_agent"
        price_num = int(p.price) if p.price else 0
        currency = p.price_currency or "ILS"

        row = [
            p.id,
            (p.title or p.address or "Объект")[:100],
            _safe_desc(p)[:5000],
            _availability(p),
            addr,
            p.latitude if p.latitude is not None else "",
            p.longitude if p.longitude is not None else "",
            _absolute(request, f"/listing/{p.id}"),
            price_num,
            currency,
            _PTYPE.get(p.property_type, "other"),
            listing_type,
            p.rooms if p.rooms is not None else "",
            p.bathrooms if p.bathrooms is not None else "",
            p.area_sqm if p.area_sqm is not None else "",
            "SQM",
        ]
        imgs = (photos + [""] * MAX_IMAGES)[:MAX_IMAGES]
        row.extend(imgs)
        w.writerow(row)
        count += 1

    csv_text = buf.getvalue()
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="facebook-homelistings.csv"',
            "X-Listings-Count": str(count),
        },
    )


@router.get("/feed/whatsapp-catalog.csv")
def whatsapp_catalog(request: Request, db: Session = Depends(get_db)):
    """CSV-фид товарного каталога (WhatsApp / Facebook Shop) — объекты как «товары»."""
    headers = [
        "id", "title", "description", "availability", "condition",
        "price", "link", "image_link", "additional_image_link", "brand",
    ]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)

    rows = db.query(Property).filter(
        Property.status == "active",
        Property.marketing_active == True,      # noqa: E712
        Property.publish_whatsapp == True,      # noqa: E712
    ).all()
    count = 0
    for p in rows:
        if not _feed_ready(p):
            continue
        photos = _photos(p)
        price = f"{_price_ils(p)} ILS"   # WhatsApp-каталог — только шекели
        w.writerow([
            p.id,
            _title_he(p)[:150],
            _desc_he(p)[:9000],
            "in stock",
            "new",
            price,
            _absolute(request, f"/listing/{p.id}"),
            photos[0],
            ",".join(photos[1:10]),
            "Beit Family",
        ])
        count += 1

    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="whatsapp-catalog.csv"',
            "X-Listings-Count": str(count),
        },
    )


@router.get("/listing/{property_id}", response_class=HTMLResponse)
def public_listing(property_id: str, request: Request, db: Session = Depends(get_db)):
    """Публичная карточка объекта — лендинг для Meta и перехода из рекламы."""
    p = db.query(Property).filter(Property.id == property_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Listing not found")

    photos = _photos(p)
    deal = "מכירה" if p.deal_type == "sale" else "השכרה"
    ils = _price_ils(p)
    price = _ltr_nums((f"{ils:,}".replace(",", " ") + " ₪") if ils else "—")
    addr = _ltr_nums(", ".join([x for x in [(p.address_he or p.address), (p.city_he or p.city)] if x]))
    title = _title_he(p)
    desc = _desc_he(p)
    meta = []
    if p.rooms is not None:
        meta.append(_ltr_nums(f"{p.rooms} חדרים"))
    if p.area_sqm:
        meta.append(_ltr_nums(f'{p.area_sqm} מ"ר'))
    if p.floor:
        meta.append(_ltr_nums(f"קומה {p.floor}"))
    og_img = photos[0] if photos else ""

    def esc(s):
        return (str(s or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    gallery = "".join(
        f'<img src="{esc(u)}" alt="" style="width:100%;border-radius:10px;margin-bottom:10px">'
        for u in photos[:12]
    )
    html = f"""<!DOCTYPE html><html lang="he" dir="rtl"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} — Beit Family</title>
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:type" content="website">
<meta property="og:image" content="{esc(og_img)}">
<style>body{{font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:760px;margin:0 auto;padding:18px;color:#1A2E4A}}
h1{{font-size:22px;margin:6px 0}}.price{{font-size:24px;font-weight:800;color:#1A2E4A}}
.badge{{display:inline-block;background:#C9A84C;color:#0F1E32;padding:3px 10px;border-radius:20px;font-weight:700;font-size:13px}}
.muted{{color:#6B7A8F}}.desc{{white-space:pre-wrap;line-height:1.6;margin-top:14px}}</style>
</head><body>
<div class="badge">{esc(deal)}</div>
<h1>{esc(title)}</h1>
<div class="price">{esc(price)}</div>
<div class="muted">📍 {esc(addr)}</div>
<div class="muted" style="margin:6px 0 14px">{esc(' · '.join(meta))}</div>
{gallery or '<div class="muted">אין תמונות</div>'}
<div class="desc">{esc(desc)}</div>
<hr style="margin:24px 0;border:none;border-top:1px solid #DDE2EA">
<div class="muted">Beit Family Realty · {esc(addr)}</div>
</body></html>"""
    return HTMLResponse(content=html)

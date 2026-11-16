#!/usr/bin/env python3
"""
import_site.py — импорт объектов НА ПРОДАЖУ с сайта beitfamily.co.il в Beit CRM.

Сайт (Django, app realty_sales) отдаёт страницы сервером целиком, поэтому читаем
их обычным requests и парсим bs4. Доступ к коду/БД сайта не нужен.

Логика:
  • берём список продаж  /realty/?type=sale  → карточки (uuid, город, заголовок,
    площадь, комнаты, цена в $);
  • для каждого объекта открываем карточку /realty/<uuid>/ → фото, санузлы,
    характеристики (парковка, махсан, лифт…), описание (с адресом);
  • создаём/обновляем объект в CRM. Дедуп по UUID сайта (guid_1c = "site:<uuid>").
  • объекты записываются на Администратора (общий фонд).

Запуск (из backend, venv активен):  python import_site.py
"""
from __future__ import annotations

import re
import sys

import requests
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from database import engine
from models import Agent, Property

BASE = "https://www.beitfamily.co.il"
LISTING_URL = BASE + "/realty/?type=sale"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; BeitCRM-import/1.0)",
    "Accept-Language": "ru,ru-RU;q=0.9,en;q=0.8,he;q=0.7",
}

# RU-метки признаков → поля модели
FEATURE_MAP = [
    (("парков",), "has_parking"),
    (("махсан", "кладов", "склад"), "has_storage"),
    (("лифт",), "has_elevator"),
    (("балкон",), "has_balcony"),
    (("мамад", 'ממ"ד', "убежищ"), "has_mamad"),
    (("кондицион",), "has_ac"),
    (("сад", "гина", "двор"), "has_garden"),
    (("бойлер", "дод шемеш", "солнеч"), "has_solar_water"),
]

PTYPE_MAP = [
    (("пентхаус", "пентхауз"), "penthouse"),
    (("дуплекс",), "duplex"),
    (("вилла",), "villa"),
    (("дом", "коттедж"), "cottage"),
    (("участок", "надел", "земл", "плот"), "land"),
    (("студи",), "studio"),
    (("коммерч", "магазин", "офис"), "commercial"),
    (("квартир", "апартамент"), "apartment"),
]


def _num(text: str):
    if not text:
        return None
    t = text.replace(",", "").replace(" ", " ").replace(" ", "")
    m = re.search(r"\d+(?:\.\d+)?", t)
    return float(m.group(0)) if m else None


def _int(text: str):
    v = _num(text)
    return int(v) if v is not None else None


def fetch(url: str) -> str:
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.text


# ── Парсинг листинга ──────────────────────────────────────────────────────────

def parse_listing(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for card in soup.select(".card-item"):
        a = card.select_one('a[href*="/realty/"]')
        if not a:
            continue
        m = re.search(r"/realty/([0-9a-fA-F-]{36})/", a.get("href", ""))
        if not m:
            continue
        uuid = m.group(1)

        bubbles = [p.get_text(" ", strip=True) for p in card.select(".bubble-item p")]
        city = bubbles[1] if len(bubbles) > 1 else ""

        title_el = card.select_one(".text-SVG > p")
        title = title_el.get_text(" ", strip=True) if title_el else ""

        area = rooms = price = None
        for si in card.select(".SVG-item"):
            img = si.select_one("img")
            p = si.select_one("p")
            if not img or not p:
                continue
            src = img.get("src", "")
            txt = p.get_text(" ", strip=True)
            if "line.svg" in src:
                area = _num(txt)
            elif "bed.svg" in src:
                rooms = _int(txt)
            elif "price.svg" in src:
                price = _num(txt)

        out.append({
            "uuid": uuid,
            "url": BASE + "/realty/%s/" % uuid,
            "city": city,
            "title": title or "Объект с сайта",
            "area": area,
            "rooms": rooms,
            "price": price,
        })
    return out


# ── Парсинг карточки ──────────────────────────────────────────────────────────

def parse_detail(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")

    images, seen = [], set()
    for img in soup.select('img[src*="/media/realty_images/"]'):
        src = img.get("src", "")
        full = src if src.startswith("http") else BASE + src
        if full not in seen:
            seen.add(full)
            images.append(full)

    # Санузлы / площадь / комнаты из инфо-блока и характеристик
    text_all = soup.get_text(" ", strip=True)
    baths = None
    mb = re.search(r"ванных[^0-9]*(\d+)", text_all, re.I)
    if mb:
        baths = int(mb.group(1))
    area = None
    ma = re.search(r"Площадь дома[^0-9]*(\d+(?:\.\d+)?)", text_all, re.I)
    if ma:
        area = float(ma.group(1))
    rooms = None
    mr = re.search(r"Всего комнат[^0-9]*(\d+)", text_all, re.I)
    if mr:
        rooms = int(mr.group(1))

    # Описание
    description = ""
    for h in soup.find_all(["h2", "h3"]):
        if "описан" in h.get_text(strip=True).lower():
            sib = h.find_next_sibling()
            if sib:
                description = sib.get_text("\n", strip=True)
            break

    # Признаки — из блока характеристик + описания
    chars_el = soup.select_one(".characteristics")
    feat_src = ((chars_el.get_text(" ", strip=True) if chars_el else "") + " " + description).lower()
    features = {}
    for keys, field in FEATURE_MAP:
        if any(k.lower() in feat_src for k in keys):
            features[field] = True

    # Адрес из описания: "ул. Вайцман, 115" и т.п.
    address = None
    mad = re.search(r"(ул\.?\s*[^,.\n]+,?\s*\d+[^,.\n]*)", description, re.I)
    if mad:
        address = mad.group(1).strip()

    return {
        "images": images,
        "bathrooms": baths,
        "area": area,
        "rooms": rooms,
        "description": description,
        "features": features,
        "address": address,
    }


def _ptype(title: str):
    t = (title or "").lower()
    for keys, val in PTYPE_MAP:
        if any(k in t for k in keys):
            return val
    return "apartment"


# ── Импорт ────────────────────────────────────────────────────────────────────

def run_import():
    print("🌐 Загрузка списка продаж с beitfamily.co.il …")
    cards = parse_listing(fetch(LISTING_URL))
    print(f"   Найдено объектов на продажу: {len(cards)}")

    with Session(engine) as db:
        admin = (db.query(Agent).filter(Agent.role == "admin").first()
                 or db.query(Agent).first())
        if not admin:
            sys.exit("Нет ни одного агента в базе — сначала создайте администратора.")

        created = updated = 0
        for c in cards:
            try:
                d = parse_detail(fetch(c["url"]))
            except Exception as exc:  # noqa: BLE001
                print(f"   ⚠️  {c['uuid']}: карточка не загрузилась ({exc})")
                d = {"images": [], "features": {}}

            area = d.get("area") or c.get("area")
            rooms = d.get("rooms") or c.get("rooms")
            address = d.get("address") or c["title"]
            photos = ",".join(d.get("images") or [])
            desc = (d.get("description") or "").strip()
            desc = (desc + f"\n\nИсточник: {c['url']}").strip()

            fields = dict(
                title=c["title"][:250],
                deal_type="sale",
                property_type=_ptype(c["title"]),
                status="active",
                address=address or "—",
                city=c["city"] or "—",
                city_ru=c["city"] or None,
                price=c["price"] if c["price"] is not None else 0.0,
                price_currency="USD",  # на сайте цены в $
                area_sqm=area,
                rooms=rooms,
                bathrooms=d.get("bathrooms"),
                photo_urls=photos or None,
                description=desc,
            )
            # признаки (по умолчанию False, ставим True найденные)
            for _, field in FEATURE_MAP:
                fields[field] = bool(d.get("features", {}).get(field))

            if area and area > 0 and fields["price"]:
                fields["price_per_sqm"] = round(fields["price"] / area, 2)

            ref = f"site:{c['uuid']}"
            prop = db.query(Property).filter(Property.guid_1c == ref).first()
            if prop:
                for k, v in fields.items():
                    setattr(prop, k, v)
                updated += 1
            else:
                prop = Property(guid_1c=ref, agent_id=admin.id, **fields)
                db.add(prop)
                created += 1

        db.commit()
        print(f"✅ Готово. Добавлено: {created}, обновлено: {updated}.")


if __name__ == "__main__":
    run_import()

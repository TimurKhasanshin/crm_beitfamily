#!/usr/bin/env python3
"""
push_to_site.py — выгрузка объектов из Beit CRM НА САЙТ beitfamily.co.il через API.

Направление: CRM → сайт (обратное к import_site.py, который тянет сайт → CRM).

Сайт — Django REST Framework + JWT. Схема: beitfamily.co.il/api/docs/.
Используемые эндпоинты:
  POST   {base}/token/                 — получить JWT (username/password админа сайта)
  GET    {base}/currencies/            — справочник валют  (id + коды/названия)
  GET    {base}/regions/               — справочник регионов (id + name_en/ru/he)
  GET    {base}/amenities/             — справочник удобств  (id + name_en/ru/he)
  POST   {base}/realty/                — создать объект   → вернёт external_id (uuid)
  PATCH  {base}/realty/{external_id}/  — обновить объект по external_id
  DELETE {base}/realty/{external_id}/  — снять объект с публикации (удалить)
  POST   {base}/realty-images/         — загрузить фото (multipart: image + realty=uuid)

Ключевой момент: external_id объекта ВЫДАЁТ САЙТ при создании (readOnly uuid).
Поэтому первый пуш нового объекта — POST (создание), полученный external_id
сохраняется в CRM (properties.site_external_id). Последующие выгрузки — PATCH
по этому external_id. Объекты, ранее импортированные С САЙТА (guid_1c='site:<uuid>'),
подхватывают свой uuid автоматически.

Какие объекты выгружаются (bulk-режим):
  status == 'active'  И  marketing_active  И  publish_site.

Запуск (из backend, venv активен, учётка в .env — SITE_API_USER/SITE_API_PASS):
  python push_to_site.py --dry-run           # ничего не шлём, показываем payload'ы
  python push_to_site.py                      # выгрузить все подходящие объекты
  python push_to_site.py --id <property_id>   # выгрузить один объект
  python push_to_site.py --limit 5            # первые 5 (для проверки)
  python push_to_site.py --with-images        # грузить и фотографии
  python push_to_site.py --delete <property_id>   # снять объект с сайта

Учётные данные НИКОГДА не хранить в коде — только в .env.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime

import requests
from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Property
from routers.feed import _photos, _safe_desc

TIMEOUT = 30


# ── Справочники: сопоставление наших значений с id на сайте ───────────────────

# Код валюты → в какое поле RealtyRequest кладём цену.
CURRENCY_PRICE_FIELD = {"USD": "price_en", "RUB": "price_ru", "ILS": "price_he"}

# Распознавание валюты сайта по name/code (на сайте: «Шекель» code 421,
# «Рубль» code 123, «USD» code USD — латинских ILS/RUB там нет).
CURRENCY_KEYWORDS = {
    "ILS": ["ils", "shekel", "шекель", "₪", "421"],
    "USD": ["usd", "dollar", "доллар", "$"],
    "RUB": ["rub", "ruble", "рубль", "руб", "₽", "123"],
    "EUR": ["eur", "euro", "евро", "€"],
}

# Булевы признаки объекта → ключевые слова для поиска удобства в справочнике сайта
# (ищем по name_ru / name_he / name_en, регистронезависимо, по вхождению).
AMENITY_KEYWORDS = {
    "has_elevator":   ["лифт", "elevator", "מעלית"],
    "has_parking":    ["парков", "parking", "חניה"],
    "has_storage":    ["махсан", "кладов", "storage", "מחסן"],
    "has_mamad":      ["мамад", "убежищ", "safe room", "shelter", "מקלט", "ממ\"ד"],
    "has_balcony":    ["балкон", "balcony", "מרפסת"],
    "has_garden":     ["сад", "двор", "garden", "גינה"],
    "has_ac":         ["кондицион", "air condition", "מיזוג"],
    "has_solar_water":["бойлер", "солнеч", "solar", "דוד"],
    "has_pool":       ["бассейн", "pool", "בריכה"],
    "accessible":     ["инвалид", "доступ", "accessible", "נגיש"],
}


class SiteError(RuntimeError):
    pass


class SiteClient:
    """Тонкий клиент к API сайта: авторизация + справочники + CRUD объектов."""

    def __init__(self, base: str, user: str, password: str):
        self.base = base.rstrip("/")
        self.user = user
        self.password = password
        self.session = requests.Session()
        self._access: str | None = None
        self._refresh: str | None = None
        self._cur_map: dict[str, int] | None = None     # код валюты → id
        self._region_map: dict[str, int] | None = None   # name.lower() → id
        self._amenity_rows: list[dict] | None = None

    # ── авторизация ──────────────────────────────────────────────────────────
    def login(self):
        if not self.user or not self.password:
            raise SiteError(
                "Нет учётных данных сайта. Задайте SITE_API_USER и SITE_API_PASS в .env"
            )
        r = self.session.post(
            f"{self.base}/token/",
            json={"username": self.user, "password": self.password},
            timeout=TIMEOUT,
        )
        if r.status_code != 200:
            raise SiteError(f"Авторизация не удалась ({r.status_code}): {r.text[:300]}")
        data = r.json()
        self._access = data.get("access")
        self._refresh = data.get("refresh")
        if not self._access:
            raise SiteError(f"В ответе /token/ нет access-токена: {data}")

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._access}"}

    def _refresh_token(self):
        if not self._refresh:
            return self.login()
        r = self.session.post(
            f"{self.base}/token/refresh/",
            json={"refresh": self._refresh}, timeout=TIMEOUT,
        )
        if r.status_code == 200:
            self._access = r.json().get("access", self._access)
        else:
            self.login()

    def _req(self, method: str, path: str, **kw):
        """HTTP с одной повторной попыткой после обновления токена на 401."""
        url = f"{self.base}{path}"
        kw.setdefault("timeout", TIMEOUT)
        h = kw.pop("headers", {})
        h.update(self._headers())
        r = self.session.request(method, url, headers=h, **kw)
        if r.status_code == 401:
            self._refresh_token()
            h.update(self._headers())
            r = self.session.request(method, url, headers=h, **kw)
        return r

    # ── справочники (ленивая загрузка + кэш) ─────────────────────────────────
    @staticmethod
    def _rows(resp) -> list[dict]:
        data = resp.json()
        if isinstance(data, dict) and "results" in data:   # пагинация DRF
            return data["results"]
        return data if isinstance(data, list) else []

    def currency_id(self, code: str) -> int | None:
        if self._cur_map is None:
            self._cur_map = {}
            rows = self._rows(self._req("GET", "/currencies/"))
            for row in rows:
                rid = row.get("id")
                hay = " ".join(str(row.get(k) or "") for k in ("name", "code")).lower()
                for cur, kws in CURRENCY_KEYWORDS.items():
                    if cur not in self._cur_map and any(kw in hay for kw in kws):
                        self._cur_map[cur] = rid
        return self._cur_map.get(code.upper())

    def region_id(self, *names: str) -> int | None:
        if self._region_map is None:
            self._region_map = {}
            rows = self._rows(self._req("GET", "/regions/"))
            for row in rows:
                rid = row.get("id")
                for key in ("name_ru", "name_he", "name_en"):
                    val = (row.get(key) or "").strip().lower()
                    if val:
                        self._region_map.setdefault(val, rid)
        for n in names:
            if n and n.strip().lower() in self._region_map:
                return self._region_map[n.strip().lower()]
        return None

    def list_amenities(self) -> list[dict]:
        """Справочник удобств сайта (id + названия на 3 языках)."""
        if self._amenity_rows is None:
            self._amenity_rows = self._rows(self._req("GET", "/amenities/"))
        return self._amenity_rows

    def amenity_ids(self, prop: Property) -> list[int]:
        if self._amenity_rows is None:
            self._amenity_rows = self._rows(self._req("GET", "/amenities/"))
        ids: list[int] = []
        for field, keywords in AMENITY_KEYWORDS.items():
            if not getattr(prop, field, False):
                continue
            for row in self._amenity_rows:
                hay = " ".join(
                    str(row.get(k) or "") for k in ("name_ru", "name_he", "name_en")
                ).lower()
                # игнорируем слишком короткие ключи (<3) — они дают ложные совпадения
                if any(len(kw) >= 3 and kw.lower() in hay for kw in keywords):
                    rid = row.get("id")
                    if rid is not None and rid not in ids:
                        ids.append(rid)
                    break
        return ids

    def list_realty(self) -> list[dict]:
        """Все объекты с сайта (с учётом пагинации DRF)."""
        out: list[dict] = []
        path = "/realty/"
        while path:
            r = self._req("GET", path)
            if r.status_code != 200:
                raise SiteError(f"GET {path} ({r.status_code}): {r.text[:300]}")
            data = r.json()
            if isinstance(data, dict) and "results" in data:
                out.extend(data["results"])
                nxt = data.get("next")
                # next — абсолютный URL; переводим в относительный путь к self.base
                path = nxt.replace(self.base, "") if nxt else None
            else:
                out.extend(data if isinstance(data, list) else [])
                path = None
        return out

    # ── CRUD объектов ────────────────────────────────────────────────────────
    def create(self, payload: dict) -> str:
        r = self._req("POST", "/realty/", json=payload)
        if r.status_code not in (200, 201):
            raise SiteError(f"POST /realty/ ({r.status_code}): {r.text[:400]}")
        return r.json().get("external_id")

    def update(self, external_id: str, payload: dict):
        r = self._req("PATCH", f"/realty/{external_id}/", json=payload)
        if r.status_code not in (200, 202):
            raise SiteError(
                f"PATCH /realty/{external_id}/ ({r.status_code}): {r.text[:400]}"
            )

    def delete(self, external_id: str):
        r = self._req("DELETE", f"/realty/{external_id}/")
        if r.status_code not in (200, 202, 204):
            raise SiteError(
                f"DELETE /realty/{external_id}/ ({r.status_code}): {r.text[:400]}"
            )

    def list_images(self, external_id: str) -> list[dict]:
        """Фото объекта на сайте (фильтр по realty==external_id, с учётом пагинации)."""
        out: list[dict] = []
        path = "/realty-images/"
        while path:
            r = self._req("GET", path)
            if r.status_code != 200:
                raise SiteError(f"GET {path} ({r.status_code}): {r.text[:200]}")
            data = r.json()
            if isinstance(data, dict) and "results" in data:
                rows = data["results"]
                nxt = data.get("next")
                path = nxt.replace(self.base, "") if nxt else None
            else:
                rows = data if isinstance(data, list) else []
                path = None
            out.extend(x for x in rows if str(x.get("realty")) == str(external_id))
        return out

    def delete_image(self, image_id) -> bool:
        r = self._req("DELETE", f"/realty-images/{image_id}/")
        return r.status_code in (200, 202, 204)

    def sync_images(self, external_id: str, urls: list[str], watermark: bool = True) -> tuple[int, int]:
        """Привести фото на сайте в соответствие с CRM: удалить старые, залить текущие.
        Возвращает (сколько залито, сколько всего пытались).

        Так правки фото (удаление/добавление) после первой публикации долетают до сайта."""
        for img in self.list_images(external_id):
            self.delete_image(img.get("id"))
        ok = 0
        for url in urls:
            if self.upload_image(external_id, url, watermark=watermark):
                ok += 1
        return ok, len(urls)

    def set_icon(self, external_id: str, url: str, watermark: bool = True) -> bool:
        """Главное фото (обложка) объекта на сайте = поле icon. Шлём как multipart PATCH."""
        if not url.lower().startswith(("http://", "https://")):
            return False
        try:
            img = self.session.get(url, timeout=TIMEOUT)
            if img.status_code != 200 or not img.content:
                return False
        except requests.RequestException:
            return False
        content = img.content
        if watermark:
            try:
                import images
                content = images.watermark_image(content)
            except Exception:
                content = img.content
        files = {"icon": ("cover.jpg", content, "image/jpeg")}
        r = self._req("PATCH", f"/realty/{external_id}/", files=files)
        return r.status_code in (200, 202)

    def upload_image(self, external_id: str, url: str, watermark: bool = True) -> bool:
        if not url.lower().startswith(("http://", "https://")):
            return False
        try:
            img = self.session.get(url, timeout=TIMEOUT)
            if img.status_code != 200 or not img.content:
                return False
        except requests.RequestException:
            return False
        content = img.content
        if watermark:
            try:
                import images
                content = images.watermark_image(content)
            except Exception:
                content = img.content   # при сбое — без знака, лишь бы фото ушло
        fname = (url.rsplit("/", 1)[-1].split("?")[0] or "photo") + ".jpg"
        files = {"image": (fname, content, "image/jpeg")}
        r = self._req("POST", "/realty-images/", data={"realty": external_id}, files=files)
        return r.status_code in (200, 201)


# ── Маппинг Property → RealtyRequest ──────────────────────────────────────────

def _site_uuid(p: Property) -> str | None:
    """external_id объекта на сайте: из нового поля или из старой схемы guid_1c."""
    if p.site_external_id:
        return p.site_external_id
    if p.guid_1c and p.guid_1c.startswith("site:"):
        return p.guid_1c.split("site:", 1)[1] or None
    return None


def _name(p: Property, lang: str) -> str:
    """Заголовок для сайта: отдельное site_name_<lang>, иначе общий title + город."""
    site = {"ru": p.site_name_ru, "he": p.site_name_he, "en": p.site_name_en}.get(lang)
    if site and site.strip():
        return site.strip()[:100]
    base = (p.title or "").strip()
    city = {"ru": p.city_ru or p.city, "he": p.city_he or p.city, "en": p.city}.get(lang)
    return (base or city or "Объект")[:100]


def _desc(p: Property, lang: str, default: str | None) -> str | None:
    """Описание для сайта: отдельное site_desc_<lang>, иначе privacy-safe описание."""
    site = {"ru": p.site_desc_ru, "he": p.site_desc_he, "en": p.site_desc_en}.get(lang)
    if site and site.strip():
        return site.strip()
    return default


def _site_photos(p: Property) -> list[str]:
    """Фото для сайта: выбранные (site_photos, первая — главная) либо все фото."""
    if p.site_photos and p.site_photos.strip():
        urls = [u.strip() for u in p.site_photos.split(",") if u.strip()]
        urls = [u for u in urls if u.lower().startswith(("http://", "https://"))]
        if urls:
            return urls
    return _photos(p)


def build_payload(p: Property, client: SiteClient | None) -> dict:
    """Собрать тело RealtyRequest. Если client=None (dry-run) — id справочников
    не резолвятся (currency/region/amenities оставляем как есть для показа)."""
    default_desc = (_safe_desc(p) or "").strip() or None

    payload: dict = {
        "name_en": _name(p, "en"),
        "name_ru": _name(p, "ru"),
        "name_he": _name(p, "he"),
        "description_en": _desc(p, "en", default_desc),
        "description_ru": _desc(p, "ru", default_desc),
        "description_he": _desc(p, "he", default_desc),
        "type": p.deal_type if p.deal_type in ("sale", "rent") else "sale",
        "is_available": (p.status == "active"),
    }

    # Цены сайта в трёх валютах (price_en=USD, price_ru=RUB, price_he=ILS).
    # Источник — явные поля site_price_*. Если шекелёвая цена не задана отдельно,
    # берём основную цену объекта (в карточке она в ₪) — это убирает баг, когда
    # шекель попадал в долларовое поле из-за price_currency='USD'.
    usd = int(p.site_price_usd or 0)
    rub = int(p.site_price_rub or 0)
    ils = int(p.site_price_ils or 0)
    if not ils:
        # основная цена объекта в карточке вводится в ₪ — трактуем её как шекели
        ils = int(p.price or 0)
    payload["price_en"] = usd
    payload["price_ru"] = rub
    payload["price_he"] = ils

    # Основная валюта карточки на сайте: ILS, если есть шекелёвая цена; иначе USD/RUB.
    primary = "ILS" if ils else ("USD" if usd else ("RUB" if rub else "ILS"))

    if p.area_sqm is not None:
        payload["area"] = int(round(p.area_sqm))
    if p.rooms is not None:
        payload["number_of_rooms"] = int(round(p.rooms))  # сайт принимает только целое
    baths = p.bathrooms if p.bathrooms is not None else p.toilets
    if baths is not None:
        payload["number_of_bathrooms"] = int(baths)
    if p.floor is not None:
        payload["floor"] = int(p.floor)
    if p.total_floors is not None:
        payload["total_floors"] = int(p.total_floors)
    payload["has_elevator"] = bool(p.has_elevator)

    # Удобства — ТОЛЬКО явно отмеченные в карточке (никакого авто-подбора).
    # Сайт отклоняет пустой список ("may not be empty"), поэтому если ничего не
    # выбрано — НЕ отправляем поле вовсе (при обновлении сайт сохранит текущие).
    amen = _explicit_amenity_ids(p)
    if amen:
        payload["amenities"] = amen

    # обязательные справочные поля
    if client is not None:
        cur_id = client.currency_id(primary) or client.currency_id(
            settings.site_default_currency_code
        )
        payload["currency"] = cur_id
        payload["region"] = client.region_id(p.city_ru, p.city_he, p.city, p.neighborhood)
    else:
        payload["currency"] = f"<{primary}>"    # dry-run: показываем код, не id
        payload["region"] = f"<{p.city or ''}>"
    return payload


def _explicit_amenity_ids(p: Property) -> list[int]:
    """Список id удобств сайта из site_amenities (пусто → []). Без авто-подбора."""
    if p.site_amenities and p.site_amenities.strip():
        return [int(x) for x in p.site_amenities.split(",") if x.strip().isdigit()]
    return []


# ── Логика выгрузки ───────────────────────────────────────────────────────────

def _select(db: Session, args) -> list[Property]:
    if args.id:
        p = db.get(Property, args.id)
        return [p] if p else []
    if args.delete:
        p = db.get(Property, args.delete)
        return [p] if p else []
    q = db.query(Property).filter(
        Property.status == "active",
        Property.marketing_active == True,   # noqa: E712
        Property.publish_site == True,       # noqa: E712
    )
    rows = q.all()
    return rows[: args.limit] if args.limit else rows


def push_one(db: Session, client: SiteClient, p: Property, with_images: bool) -> str:
    payload = build_payload(p, client)
    if payload.get("currency") is None:
        raise SiteError(
            f"не удалось сопоставить валюту '{p.price_currency}' со справочником сайта"
        )
    ext = _site_uuid(p)
    if ext:
        client.update(ext, payload)
        action = "обновлён"
    else:
        ext = client.create(payload)
        action = "создан"
    # Фото синхронизируем для ОБОИХ случаев (создание и обновление): удаляем
    # старые на сайте и заливаем текущие из CRM — иначе правки фото после первой
    # публикации не долетают до сайта. Главное фото дополнительно ставим как icon.
    photos_ok = photos_total = 0
    if with_images:
        urls = _site_photos(p)
        photos_ok, photos_total = client.sync_images(ext, urls, watermark=True)
        if urls:
            client.set_icon(ext, urls[0], watermark=True)   # первая — главная/обложка
    # сохраняем связь и отметку времени
    p.site_external_id = ext
    p.site_synced_at = datetime.utcnow()
    db.commit()
    return action, photos_ok, photos_total


def site_link(external_id: str) -> str:
    base = (settings.site_public_base or "https://www.beitfamily.co.il").rstrip("/")
    return f"{base}/realty/{external_id}/"


def publish_one_property(db: Session, prop: Property, upload_images: bool = True) -> dict:
    """Опубликовать один объект на сайт (для кнопки в админке).
    Возвращает {action, external_id, photos_ok, photos_total}.

    Бросает SiteError при проблемах (нет учётки, ошибка API, валюта и т.п.)."""
    client = SiteClient(settings.site_api_base, settings.site_api_user, settings.site_api_pass)
    client.login()
    action, photos_ok, photos_total = push_one(db, client, prop, with_images=upload_images)
    return {
        "action": action, "external_id": prop.site_external_id,
        "photos_ok": photos_ok, "photos_total": photos_total,
    }


def main():
    ap = argparse.ArgumentParser(description="Выгрузка объектов CRM → сайт beitfamily.co.il")
    ap.add_argument("--dry-run", action="store_true", help="не слать запросы, показать payload'ы")
    ap.add_argument("--id", help="выгрузить один объект по его id в CRM")
    ap.add_argument("--delete", help="снять объект с сайта по его id в CRM")
    ap.add_argument("--limit", type=int, default=0, help="ограничить число объектов")
    ap.add_argument("--with-images", action="store_true", help="грузить фото при создании")
    args = ap.parse_args()

    with Session(engine) as db:
        props = _select(db, args)
        if not props:
            print("Нет объектов под условия выгрузки.")
            return

        # ── dry-run: просто печатаем, сеть не трогаем ───────────────────────
        if args.dry_run:
            import json
            print(f"🔎 DRY-RUN: {len(props)} объект(ов). Запросы НЕ отправляются.\n")
            for p in props:
                ext = _site_uuid(p)
                tag = f"PATCH /realty/{ext}/" if ext else "POST /realty/ (новый)"
                print(f"── {p.id}  [{tag}]")
                print(json.dumps(build_payload(p, None), ensure_ascii=False, indent=2))
                print()
            print("Справочные id (currency/region/amenities) резолвятся на сайте "
                  "в боевом запуске. Укажите SITE_API_USER/SITE_API_PASS в .env и "
                  "запустите без --dry-run.")
            return

        # ── боевой режим ────────────────────────────────────────────────────
        client = SiteClient(settings.site_api_base, settings.site_api_user,
                            settings.site_api_pass)
        try:
            client.login()
        except SiteError as e:
            print(f"❌ {e}")
            sys.exit(1)

        if args.delete:
            p = props[0]
            ext = _site_uuid(p)
            if not ext:
                print(f"У объекта {p.id} нет external_id на сайте — нечего снимать.")
                return
            client.delete(ext)
            p.site_external_id = None
            p.site_synced_at = datetime.utcnow()
            db.commit()
            print(f"🗑️  Объект {p.id} снят с сайта.")
            return

        ok = created = updated = failed = 0
        for p in props:
            try:
                action, ph_ok, ph_total = push_one(db, client, p, args.with_images)
                ok += 1
                created += action == "создан"
                updated += action == "обновлён"
                ph = f", фото {ph_ok}/{ph_total}" if args.with_images else ""
                print(f"✅ {p.id} — {action} ({p.site_external_id}){ph}")
            except SiteError as e:
                failed += 1
                print(f"⚠️  {p.id} — пропущен: {e}")
        print(f"\nИтого: выгружено {ok} (создано {created}, обновлено {updated}), "
              f"ошибок {failed}.")


if __name__ == "__main__":
    main()

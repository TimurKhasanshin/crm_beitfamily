"""
photos.py — логика фото объектов поверх таблицы PropertyPhoto.

Таблица PropertyPhoto — источник правды. Колонки Property.photo_urls / site_photos
остаются производными (их читают фиды и выгрузка на сайт): после любого изменения
фото вызываем recompute_property_photos().
"""
from __future__ import annotations

import images
import storage
from config import settings
from models import Property, PropertyPhoto


def photo_public_url(photo: PropertyPhoto) -> str:
    """Абсолютный URL фото: внешняя ссылка или наш файл в /media/."""
    if photo.url:
        return photo.url
    if photo.path:
        base = (settings.media_base_url or "https://crm.beitfamily.co.il").rstrip("/")
        return f"{base}/media/{photo.path}"
    return ""


def _ordered(photos) -> list[PropertyPhoto]:
    # главное фото первым, далее по sort_order
    return sorted(photos, key=lambda p: (not p.is_main, p.sort_order or 0))


def build_photo_out(photo: PropertyPhoto) -> dict:
    """Данные фото для API (PhotoOut): публичный URL + флаги."""
    return {
        "id": photo.id,
        "url": photo_public_url(photo),
        "is_site": bool(photo.is_site),
        "is_main": bool(photo.is_main),
        "sort_order": photo.sort_order or 0,
        "source": photo.source or "admin",
    }


def photos_out(prop: Property) -> list[dict]:
    return [build_photo_out(p) for p in _ordered(list(prop.photos))]


def recompute_property_photos(prop: Property) -> None:
    """Пересобрать photo_urls (все) и site_photos (для сайта) из строк PropertyPhoto."""
    ph = _ordered(list(prop.photos))
    all_urls = [u for u in (photo_public_url(p) for p in ph) if u]
    site_urls = [u for u in (photo_public_url(p) for p in ph if p.is_site) if u]
    prop.photo_urls = ", ".join(all_urls) or None
    prop.site_photos = ", ".join(site_urls) or None


def _next_order(prop: Property) -> int:
    orders = [p.sort_order or 0 for p in prop.photos]
    return (max(orders) + 1) if orders else 0


def add_uploaded_photo(db, prop: Property, data: bytes,
                       source: str = "admin", is_site: bool = False) -> PropertyPhoto:
    """Сжать и сохранить загруженный файл, создать строку фото. Вызвать recompute после."""
    comp = images.compress_image(data)
    photo = PropertyPhoto(property_id=prop.id, source=source,
                          is_site=is_site, sort_order=_next_order(prop))
    photo.property = prop            # добавит в prop.photos сразу
    db.add(photo)
    db.flush()                       # получить id
    photo.path = storage.save_bytes(prop.id, photo.id, comp)
    if not any(p.is_main for p in prop.photos):
        photo.is_main = True
    return photo


def add_url_photo(db, prop: Property, url: str,
                  source: str = "admin", is_site: bool = False, is_main: bool = False) -> PropertyPhoto:
    """Добавить фото по внешней ссылке (без загрузки файла)."""
    photo = PropertyPhoto(property_id=prop.id, source=source, url=url.strip(),
                          is_site=is_site, is_main=is_main, sort_order=_next_order(prop))
    photo.property = prop
    db.add(photo)
    return photo


def delete_photo(db, photo: PropertyPhoto) -> None:
    if photo.path:
        storage.delete_file(photo.path)
    db.delete(photo)

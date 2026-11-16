"""
yad2_import.py — импорт объекта недвижимости по ссылке с Yad2.

Стратегия «best-effort»: Yad2 отдаёт серверные OpenGraph/мета-теги (og:title,
og:description, og:image) даже без JavaScript — они используются для превью в
соцсетях. Из них и из текста описания на иврите извлекаем максимум полей.
Ненайденные поля остаются пустыми — админ дополнит вручную.

Зависимости — только стандартная библиотека (urllib + re), чтобы не тянуть
requests/bs4 в окружение.
"""
from __future__ import annotations

import html as _html
import re
import ssl
import time
import urllib.request
from urllib.parse import quote

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)
# Более «браузерный» набор заголовков — реже триггерит анти-бот заглушку Yad2.
# Accept-Encoding намеренно не задаём (identity), чтобы не декодировать gzip вручную.
_HEADERS = {
    "User-Agent": _UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "he-IL,he;q=0.9,en-US;q=0.8,en;q=0.7,ru;q=0.6",
    "Referer": "https://www.yad2.co.il/yad1",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "sec-ch-ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"macOS"',
    "Connection": "keep-alive",
}


class Yad2Error(Exception):
    """Ошибка загрузки или разбора страницы Yad2."""


def _ascii_safe_url(url: str) -> str:
    """Экранирует не-ASCII символы в URL (иврит и т.п.), не ломая уже готовые %XX."""
    return quote(url, safe="%/:@=&?#+!$,;'~()*[]")


def fetch_html(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(_ascii_safe_url(url), headers=_HEADERS)
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read()
    except Exception as exc:  # noqa: BLE001
        raise Yad2Error(f"Не удалось загрузить страницу: {exc}") from exc
    return raw.decode("utf-8", "ignore")


def _meta(html: str, key: str) -> str | None:
    """Достаёт content мета-тега по property=/name= (в любом порядке атрибутов)."""
    patterns = [
        r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]*content=["\']([^"\']*)["\']',
        r'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']%s["\']',
    ]
    for pat in patterns:
        m = re.search(pat % re.escape(key), html, re.I)
        if m:
            return _html.unescape(m.group(1)).strip()
    return None


def _title_tag(html: str) -> str | None:
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    return _html.unescape(m.group(1)).strip() if m else None


def _gallery(html: str, limit: int = 20) -> list[str]:
    urls = re.findall(r'https://[^\s"\'<>]+?\.(?:webp|jpe?g|png)', html, re.I)
    seen, out = set(), []
    for u in urls:
        if "yad2" not in u and "treedis" not in u:
            continue
        if any(x in u for x in ("logo", "sprite", "icon", "favicon", "map")):
            continue
        if u not in seen:
            seen.add(u)
            out.append(u)
        if len(out) >= limit:
            break
    return out


# ── Разбор ивритского текста ──────────────────────────────────────────────────

_DIGITS = r"[0-9٠-٩]"


def _num(s: str) -> float | None:
    s = s.replace(",", "").replace("‏", "").replace("‎", "").strip()
    m = re.search(r"\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def parse_fields(title: str, desc: str, html: str = "") -> dict:
    """Извлекает поля объекта из заголовка/описания/страницы. Без сетевых вызовов."""
    title = (title or "").strip()
    desc = (desc or "").strip()
    text = title + " . " + desc

    data: dict = {}

    # Тип сделки
    if re.search(r"להשכרה|השכרה|לשכירות|שכירות", text):
        data["deal_type"] = "rent"
    elif re.search(r"למכירה|מכירה", text):
        data["deal_type"] = "sale"

    # Адрес / район / город из описания.
    # Основной шаблон Yad2: "...<тип сделки> ב<улица номер>, <район>, <город> מבית".
    # Привязка к слову типа сделки даёт точный старт адреса (в тексте много букв «ב»).
    loc = re.search(
        r"(?:להשכרה|השכרה|למכירה|מכירה)\s*ב([^,|]+?),\s*([^,|]+?),\s*([^,|.]+?)\s*(?:מבית|\.|\||$)",
        desc,
    )
    if loc:
        data["address_he"] = loc.group(1).strip()
        data["neighborhood"] = loc.group(2).strip()
        data["city_he"] = loc.group(3).strip()
    else:
        # Общий шаблон: последняя тройка "…, район, город מבית" (адрес может быть шумным).
        loc2 = re.search(r",\s*([^,|]+?),\s*([^,|.]+?)\s*(?:מבית|\.|\|)", desc)
        if loc2:
            data["neighborhood"] = loc2.group(1).strip()
            data["city_he"] = loc2.group(2).strip()
        else:
            # Запасной вариант из заголовка: "... - <район>, <город> | ..."
            m2 = re.search(r"-\s*([^,|]+?),\s*([^,|]+?)\s*\|", title)
            if m2:
                data["neighborhood"] = m2.group(1).strip()
                data["city_he"] = m2.group(2).strip()

    # Комнаты: диапазон "3.5-6 חדרים" (берём минимум) или "4 חדרים"
    mr = re.search(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*חדרים", text)
    if mr:
        data["rooms"] = int(float(mr.group(1)))
    else:
        mr1 = re.search(r"(\d+(?:\.\d+)?)\s*חדרים", text)
        if mr1:
            data["rooms"] = int(float(mr1.group(1)))

    # Площадь: "120 מ״ר" / "מ"ר"
    ma = re.search(r"(\d+(?:\.\d+)?)\s*מ[\"״׳']?ר", text)
    if ma:
        data["area_sqm"] = float(ma.group(1))

    # Цена: "החל מ-₪ 5,800" или просто "₪ 1,200,000"
    mp = re.search(r"החל\s*מ[-\s]*₪[\s‏‎]*([\d,]+)", text)
    if not mp:
        mp = re.search(r"₪[\s‏‎]*([\d,]{3,})", text)
    if mp:
        data["price"] = _num(mp.group(1))

    # Запасное извлечение адреса: токен с номером дома прямо перед районом.
    if not data.get("address_he") and data.get("neighborhood"):
        m3 = re.search(r"ב([^,|]*\d[^,|]*?)\s*,\s*" + re.escape(data["neighborhood"]), desc)
        if m3:
            data["address_he"] = m3.group(1).strip()

    # Тип сделки по величине цены, если не распознан из текста
    # (аренда в Израиле — тысячи ₪/мес, продажа — миллионы).
    if "deal_type" not in data and data.get("price") is not None:
        data["deal_type"] = "sale" if data["price"] >= 50000 else "rent"

    return data


def _is_loader(title: str, desc: str) -> bool:
    """Yad2 иногда отдаёт временную страницу-заглушку («Loader page») вместо контента."""
    probe = f"{title} {desc}".lower()
    return "loader" in probe or "just a moment" in probe or "are you a robot" in probe


def _extract_meta(html: str):
    title = _meta(html, "og:title") or _title_tag(html) or ""
    desc = _meta(html, "og:description") or _meta(html, "description") or ""
    image = _meta(html, "og:image")
    return title.strip(), desc.strip(), image


def parse_yad2(url: str) -> dict:
    """Скачивает страницу Yad2 и возвращает словарь полей для PropertyCreate."""
    if not re.match(r"^https?://(www\.)?yad2\.co\.il/", url.strip(), re.I):
        raise Yad2Error("Ссылка должна вести на yad2.co.il")

    # До 3 попыток: анти-бот Yad2 иногда возвращает страницу-загрузчик — повторяем.
    html = title = desc = image = None
    for attempt in range(3):
        html = fetch_html(url)
        title, desc, image = _extract_meta(html)
        if title and desc and not _is_loader(title, desc):
            break
        if attempt < 2:
            time.sleep(1.5)

    if _is_loader(title, desc):
        raise Yad2Error(
            "Yad2 вернул временную страницу-заглушку (защита от ботов). "
            "Импортируйте через браузерный букмарклет (вставьте HTML страницы)."
        )
    return parse_yad2_html(html, source_url=url)


def parse_yad2_html(html: str, source_url: str = "") -> dict:
    """Разбирает уже готовый HTML страницы Yad2 (например, скопированный букмарклетом
    из браузера, где защита PerimeterX уже пройдена) → словарь полей PropertyCreate."""
    if not html or len(html) < 200:
        raise Yad2Error("Пустой или слишком короткий HTML страницы.")
    title, desc, image = _extract_meta(html)
    if _is_loader(title, desc):
        raise Yad2Error(
            "Это страница-заглушка Yad2, а не объявление. Откройте само объявление "
            "в браузере, дождитесь загрузки и запустите букмарклет ещё раз."
        )
    if not title and not desc:
        raise Yad2Error(
            "В HTML не найдены данные объявления (нет og-тегов). "
            "Убедитесь, что скопирована страница объявления целиком."
        )

    url = source_url
    fields = parse_fields(title, desc, html)

    photos = []
    if image:
        photos.append(image)
    for u in _gallery(html):
        if u not in photos:
            photos.append(u)

    # Значения по умолчанию для обязательных полей
    city_he = fields.get("city_he")
    address_he = fields.get("address_he")
    result = {
        "title": (title or "Импорт Yad2")[:250],
        "deal_type": fields.get("deal_type", "rent"),
        "property_type": "apartment",
        "address": address_he or fields.get("neighborhood") or city_he or "—",
        "address_he": address_he,
        "city": city_he or "—",
        "city_he": city_he,
        "neighborhood": fields.get("neighborhood"),
        "price": fields.get("price") if fields.get("price") is not None else 0.0,
        "price_currency": "ILS",
        "rooms": fields.get("rooms"),
        "area_sqm": fields.get("area_sqm"),
        "photo_urls": ",".join(photos) if photos else None,
        "description": (desc + (f"\n\nИсточник: {url}" if url else "")).strip(),
        "status": "active",
    }
    return result

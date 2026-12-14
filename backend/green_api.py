"""
green_api.py — клиент Green API (WhatsApp) для обогащения контактов и рассылок.

Методы (https://green-api.com/en/docs/api/):
  • checkWhatsapp   — есть ли WhatsApp на номере
  • getContactInfo  — имя профиля / имя из телефонной книги / аватар
  • getAvatar       — аватар (запасной вариант)
  • getStateInstance — состояние подключения (проверка настроек)
  • sendMessage     — отправка текстового сообщения (для рассылок — этап 2)

Параметры подключения администратор задаёт в «Настройках» (таблица settings).
Пустое поле в БД → берётся значение из .env/config (как SMTP).
"""
from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from typing import Optional

import requests
import urllib3
from sqlalchemy.orm import Session

from app_settings import get_settings
from config import settings as env_settings

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

TIMEOUT = 25
MAX_AVATAR_BYTES = 5 * 1024 * 1024


class GreenApiError(Exception):
    """Ошибка обращения к Green API. status — код, который отдаём клиенту CRM."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


class _BadRequest(GreenApiError):
    pass


@dataclass
class WhatsAppProfile:
    exists: bool
    chat_id: str = ""
    name: str = ""
    avatar: Optional[bytes] = None
    avatar_ext: str = "jpg"
    avatar_hidden: bool = False


@dataclass
class GreenApiConfig:
    api_url: str
    id_instance: str
    token: str
    country_code: str

    @property
    def configured(self) -> bool:
        return bool(self.api_url and self.id_instance and self.token)


def resolve_config(db: Session) -> GreenApiConfig:
    s = get_settings(db)
    return GreenApiConfig(
        api_url=(s.green_api_url or env_settings.green_api_url or "").strip().rstrip("/"),
        id_instance=(s.green_api_id_instance or env_settings.green_api_id_instance or "").strip(),
        token=(s.green_api_token or env_settings.green_api_token or "").strip(),
        country_code=(s.wa_default_country_code or env_settings.default_phone_country_code or "972").strip(),
    )


def normalize_phone(raw: Optional[str], country_code: str = "972") -> Optional[str]:
    """Международный формат без «+»: 9725XXXXXXXX. Локальный 0XX → код страны."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = country_code + digits[1:]
    if not 11 <= len(digits) <= 16:
        return None
    return digits


def _call(cfg: GreenApiConfig, method: str, payload: Optional[dict] = None) -> dict:
    """payload=None → GET (служебные методы), иначе POST с JSON."""
    url = f"{cfg.api_url}/waInstance{cfg.id_instance}/{method}/{cfg.token}"
    try:
        if payload is None:
            resp = requests.get(url, timeout=TIMEOUT, verify=False)
        else:
            resp = requests.post(url, json=payload, timeout=TIMEOUT, verify=False)
    except requests.exceptions.Timeout:
        raise GreenApiError("Green API не ответил вовремя", 504)
    except requests.exceptions.RequestException as exc:
        raise GreenApiError(f"Нет связи с Green API: {exc.__class__.__name__}", 502)

    if resp.status_code in (401, 403):
        raise GreenApiError("Green API отклонил ключ — проверьте idInstance и токен", 502)
    if resp.status_code == 429:
        raise GreenApiError("Превышена частота запросов к Green API, повторите позже", 429)
    if resp.status_code == 466:
        raise GreenApiError("Исчерпан лимит тарифа Green API", 429)
    if resp.status_code == 400:
        raise _BadRequest(f"Green API {method}: запрос отклонён (400)", 502)
    if resp.status_code >= 400:
        raise GreenApiError(f"Green API {method}: HTTP {resp.status_code}", 502)
    try:
        return resp.json() or {}
    except ValueError:
        raise GreenApiError(f"Green API {method}: непонятный ответ", 502)


def _check_whatsapp(cfg: GreenApiConfig, phone: str) -> dict:
    try:
        return _call(cfg, "checkWhatsapp", {"chatId": f"{phone}@c.us"})
    except _BadRequest:
        return _call(cfg, "checkWhatsapp", {"phoneNumber": int(phone)})


def instance_state(cfg: GreenApiConfig) -> str:
    if not cfg.configured:
        raise GreenApiError("Green API не настроен: заполните адрес, idInstance и токен", 503)
    return str(_call(cfg, "getStateInstance").get("stateInstance") or "unknown")


def send_message(cfg: GreenApiConfig, phone: str, text: str) -> str:
    """Отправить текст на номер (междунар. формат без +). Возвращает idMessage."""
    if not cfg.configured:
        raise GreenApiError("Интеграция с WhatsApp не настроена", 503)
    res = _call(cfg, "sendMessage", {"chatId": f"{phone}@c.us", "message": text})
    return str(res.get("idMessage") or "")


def send_file_by_upload(cfg: GreenApiConfig, phone: str, data: bytes,
                        filename: str, caption: str = "") -> str:
    """Отправить файл (картинку/документ) загрузкой тела. Возвращает idMessage."""
    if not cfg.configured:
        raise GreenApiError("Интеграция с WhatsApp не настроена", 503)
    url = f"{cfg.api_url}/waInstance{cfg.id_instance}/sendFileByUpload/{cfg.token}"
    form = {"chatId": f"{phone}@c.us", "fileName": filename}
    if caption:
        form["caption"] = caption
    try:
        resp = requests.post(
            url, data=form,
            files={"file": (filename, data, "application/octet-stream")},
            timeout=TIMEOUT, verify=False,
        )
    except requests.exceptions.Timeout:
        raise GreenApiError("Green API не ответил вовремя", 504)
    except requests.exceptions.RequestException as exc:
        raise GreenApiError(f"Нет связи с Green API: {exc.__class__.__name__}", 502)
    if resp.status_code in (401, 403):
        raise GreenApiError("Green API отклонил ключ — проверьте idInstance и токен", 502)
    if resp.status_code == 429 or resp.status_code == 466:
        raise GreenApiError("Превышена частота/лимит Green API, повторите позже", 429)
    if resp.status_code >= 400:
        raise GreenApiError(f"Green API sendFileByUpload: HTTP {resp.status_code}", 502)
    try:
        return str((resp.json() or {}).get("idMessage") or "")
    except ValueError:
        raise GreenApiError("Green API sendFileByUpload: непонятный ответ", 502)


def _decode_avatar(b64: str) -> Optional[bytes]:
    if not b64:
        return None
    if "," in b64 and b64.lstrip().startswith("data:"):
        b64 = b64.split(",", 1)[1]
    try:
        data = base64.b64decode(b64, validate=False)
    except ValueError:
        return None
    return data if 0 < len(data) <= MAX_AVATAR_BYTES else None


def _download_avatar(url: str) -> Optional[bytes]:
    if not url.startswith("https://"):
        return None
    try:
        resp = requests.get(url, timeout=TIMEOUT, verify=False, allow_redirects=True)
    except requests.exceptions.RequestException:
        return None
    if resp.status_code != 200 or not 0 < len(resp.content) <= MAX_AVATAR_BYTES:
        return None
    return resp.content


def _image_ext(data: bytes) -> Optional[str]:
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def fetch_profile(cfg: GreenApiConfig, phone: str) -> WhatsAppProfile:
    if not cfg.configured:
        raise GreenApiError("Интеграция с WhatsApp не настроена — обратитесь к администратору", 503)

    check = _check_whatsapp(cfg, phone)
    if not check.get("existsWhatsapp"):
        return WhatsAppProfile(exists=False)

    chat_id = f"{phone}@c.us"
    info = _call(cfg, "getContactInfo", {"chatId": chat_id})
    name = (info.get("name") or info.get("contactName") or "").strip()

    avatar = _decode_avatar(info.get("base64Avatar") or "")
    if not avatar and info.get("avatar"):
        avatar = _download_avatar(info["avatar"])

    hidden = False
    if not avatar:
        av = _call(cfg, "getAvatar", {"chatId": chat_id})
        avatar = _decode_avatar(av.get("base64Avatar") or "")
        if not avatar and av.get("urlAvatar"):
            avatar = _download_avatar(av["urlAvatar"])
        hidden = not avatar and av.get("available") is False

    ext = _image_ext(avatar) if avatar else None
    if avatar and not ext:
        avatar = None

    return WhatsAppProfile(
        exists=True, chat_id=chat_id, name=name,
        avatar=avatar, avatar_ext=ext or "jpg", avatar_hidden=hidden,
    )

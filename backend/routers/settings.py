"""
Системные настройки — доступны только пользователю с ролью admin.
"""
import re

from fastapi import APIRouter, Depends, HTTPException

from sqlalchemy.orm import Session

import green_api
from app_settings import get_settings
from auth import get_current_agent
from database import get_db
from email_utils import resolve_smtp, send_email
from models import Agent
from schemas import (
    SettingsOut,
    SettingsUpdate,
    SmtpSettingsOut,
    SmtpSettingsUpdate,
    SmtpTestRequest,
    WhatsAppSettingsOut,
    WhatsAppSettingsUpdate,
    WhatsAppTestOut,
)

router = APIRouter(tags=["settings"])


def require_admin_only(agent: Agent = Depends(get_current_agent)) -> Agent:
    if agent.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return agent


@router.get("/settings-admin/", response_model=SettingsOut)
def read_settings(
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin_only),
):
    return get_settings(db)


@router.patch("/settings-admin/", response_model=SettingsOut)
def update_settings(
    data: SettingsUpdate,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin_only),
):
    s = get_settings(db)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(s, field, value)
    if s.birthday_reminder_days is not None and s.birthday_reminder_days < 0:
        s.birthday_reminder_days = 0
    db.commit()
    db.refresh(s)
    return s


# ── SMTP settings ─────────────────────────────────────────────────────────────

def _smtp_out(s) -> SmtpSettingsOut:
    return SmtpSettingsOut(
        smtp_host=s.smtp_host or "",
        smtp_port=s.smtp_port or 587,
        smtp_user=s.smtp_user or "",
        smtp_from=s.smtp_from or "",
        smtp_from_name=s.smtp_from_name or "Beit CRM",
        smtp_use_tls=bool(s.smtp_use_tls),
        smtp_use_ssl=bool(s.smtp_use_ssl),
        smtp_password_set=bool(s.smtp_password),
    )


@router.get("/smtp-settings/", response_model=SmtpSettingsOut)
def read_smtp_settings(
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin_only),
):
    return _smtp_out(get_settings(db))


@router.patch("/smtp-settings/", response_model=SmtpSettingsOut)
def update_smtp_settings(
    data: SmtpSettingsUpdate,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin_only),
):
    s = get_settings(db)
    payload = data.model_dump(exclude_unset=True)

    # Пароль обновляем только если передана непустая строка (пустая = не менять)
    pwd = payload.pop("smtp_password", None)
    if pwd:
        s.smtp_password = pwd

    for field, value in payload.items():
        setattr(s, field, "" if value is None else value)

    db.commit()
    db.refresh(s)
    return _smtp_out(s)


@router.post("/smtp-settings/test")
def test_smtp_settings(
    data: SmtpTestRequest,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin_only),
):
    """Отправить тестовое письмо на указанный адрес текущими настройками SMTP."""
    cfg = resolve_smtp(db)
    if not cfg.configured:
        raise HTTPException(status_code=400, detail="SMTP is not configured (host/from required)")
    ok, error = send_email(
        cfg,
        to=data.to,
        subject="Тест SMTP · Beit CRM",
        text_body="Это тестовое письмо из Beit CRM. Если вы его получили — SMTP настроен верно.",
    )
    if not ok:
        raise HTTPException(status_code=400, detail=f"Send failed: {error}")
    return {"detail": "Test email sent"}


# ── WhatsApp / Green API settings ─────────────────────────────────────────────

def _wa_out(db: Session) -> WhatsAppSettingsOut:
    s = get_settings(db)
    return WhatsAppSettingsOut(
        green_api_url=s.green_api_url or "",
        green_api_id_instance=s.green_api_id_instance or "",
        wa_default_country_code=s.wa_default_country_code or "972",
        green_api_token_set=bool(s.green_api_token),
        configured=green_api.resolve_config(db).configured,
    )


@router.get("/whatsapp-settings/", response_model=WhatsAppSettingsOut)
def read_whatsapp_settings(db: Session = Depends(get_db), _: Agent = Depends(require_admin_only)):
    return _wa_out(db)


@router.patch("/whatsapp-settings/", response_model=WhatsAppSettingsOut)
def update_whatsapp_settings(
    data: WhatsAppSettingsUpdate,
    db: Session = Depends(get_db),
    _: Agent = Depends(require_admin_only),
):
    s = get_settings(db)
    payload = data.model_dump(exclude_unset=True)

    token = (payload.pop("green_api_token", None) or "").strip()
    if token:
        s.green_api_token = token

    if "green_api_url" in payload:
        url = (payload["green_api_url"] or "").strip().rstrip("/")
        if url and not url.startswith("https://"):
            raise HTTPException(status_code=400, detail="Адрес Green API должен начинаться с https://")
        s.green_api_url = url
    if "green_api_id_instance" in payload:
        inst = (payload["green_api_id_instance"] or "").strip()
        if inst and not inst.isdigit():
            raise HTTPException(status_code=400, detail="idInstance состоит только из цифр")
        s.green_api_id_instance = inst
    if "wa_default_country_code" in payload:
        code = re.sub(r"\D", "", payload["wa_default_country_code"] or "")
        if not 1 <= len(code) <= 4:
            raise HTTPException(status_code=400, detail="Код страны — от 1 до 4 цифр")
        s.wa_default_country_code = code

    db.commit()
    return _wa_out(db)


@router.post("/whatsapp-settings/test", response_model=WhatsAppTestOut)
def test_whatsapp_settings(db: Session = Depends(get_db), _: Agent = Depends(require_admin_only)):
    """Проверка подключения сохранёнными настройками: состояние инстанса Green API."""
    try:
        state = green_api.instance_state(green_api.resolve_config(db))
    except green_api.GreenApiError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    return WhatsAppTestOut(state=state, authorized=state == "authorized")

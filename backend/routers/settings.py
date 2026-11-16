"""
Системные настройки — доступны только пользователю с ролью admin.
"""
from fastapi import APIRouter, Depends, HTTPException

from sqlalchemy.orm import Session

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

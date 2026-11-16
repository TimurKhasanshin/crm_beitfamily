import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from auth import create_access_token, get_current_agent, hash_password, verify_password
from config import settings
from database import get_db
from email_utils import resolve_smtp, send_password_reset_email
from models import Agent, PasswordResetToken
from schemas import (
    AgentCreate,
    AgentOut,
    AgentUpdate,
    ChangeEmail,
    ChangePassword,
    ForgotPassword,
    ResetPassword,
    Token,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AgentOut, status_code=201)
def register(data: AgentCreate, db: Session = Depends(get_db)):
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


@router.post("/token", response_model=Token)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    agent = db.query(Agent).filter(Agent.email == form.username).first()
    if not agent or not verify_password(form.password, agent.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    token = create_access_token({"sub": agent.id})
    return {"access_token": token, "token_type": "bearer"}


@router.get("/me", response_model=AgentOut)
def get_me(agent: Agent = Depends(get_current_agent)):
    """Current agent profile — used on Home and Profile screens."""
    return agent


@router.patch("/me", response_model=AgentOut)
def update_me(
    data: AgentUpdate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    """Update editable profile fields."""
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(agent, field, value)
    db.commit()
    db.refresh(agent)
    return agent


@router.post("/change-password", status_code=204)
def change_password(
    data: ChangePassword,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    """Security section — verify current password then set new one."""
    if not verify_password(data.current_password, agent.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    agent.hashed_password = hash_password(data.new_password)
    db.commit()


@router.post("/change-email", response_model=AgentOut)
def change_email(
    data: ChangeEmail,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    """Profile → change own email. Requires current password confirmation."""
    if not verify_password(data.current_password, agent.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    new_email = data.new_email.strip().lower()
    if new_email == (agent.email or "").lower():
        raise HTTPException(status_code=400, detail="New email is the same as the current one")

    existing = db.query(Agent).filter(Agent.email == new_email).first()
    if existing and existing.id != agent.id:
        raise HTTPException(status_code=400, detail="Email already registered")

    agent.email = new_email
    db.commit()
    db.refresh(agent)
    return agent


# ─── Password recovery via email ─────────────────────────────────────────────

def _app_base_url(request: Request) -> str:
    """
    Базовый адрес приложения для ссылки сброса.

    Приоритет: явно заданный settings.frontend_base_url → домен из входящего
    запроса (с учётом заголовков прокси X-Forwarded-Proto / X-Forwarded-Host).
    """
    if settings.frontend_base_url:
        return settings.frontend_base_url.rstrip("/")
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
    )
    return f"{proto}://{host}"


@router.post("/forgot-password", status_code=202)
def forgot_password(data: ForgotPassword, request: Request, db: Session = Depends(get_db)):
    """
    Запрос ссылки восстановления пароля.

    Всегда отвечает 202 (не раскрывает, существует ли email). Если аккаунт
    найден и активен — создаёт одноразовый токен и отправляет письмо со ссылкой.
    """
    email = data.email.strip().lower()
    agent = db.query(Agent).filter(Agent.email == email).first()

    if agent and agent.is_active:
        # Аннулируем прежние неиспользованные токены этого агента
        db.query(PasswordResetToken).filter(
            PasswordResetToken.agent_id == agent.id,
            PasswordResetToken.used == False,  # noqa: E712
        ).update({PasswordResetToken.used: True})

        token = secrets.token_urlsafe(32)
        prt = PasswordResetToken(
            agent_id=agent.id,
            token=token,
            expires_at=datetime.utcnow() + timedelta(minutes=settings.reset_token_expire_minutes),
        )
        db.add(prt)
        db.commit()

        reset_url = f"{_app_base_url(request)}/app/agent/?reset={token}"
        send_password_reset_email(
            resolve_smtp(db),
            agent.email,
            agent.name or agent.email,
            reset_url,
            lang=agent.preferred_lang or "ru",
        )

    return {"detail": "If the account exists, a reset link has been sent"}


@router.post("/reset-password", status_code=204)
def reset_password(data: ResetPassword, db: Session = Depends(get_db)):
    """Устанавливает новый пароль по одноразовому токену из письма."""
    if len(data.new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    prt = db.query(PasswordResetToken).filter(
        PasswordResetToken.token == data.token
    ).first()

    if not prt or prt.used or prt.expires_at < datetime.utcnow():
        raise HTTPException(status_code=400, detail="Invalid or expired reset link")

    agent = db.get(Agent, prt.agent_id)
    if not agent:
        raise HTTPException(status_code=400, detail="Invalid or expired reset link")

    agent.hashed_password = hash_password(data.new_password)
    prt.used = True
    db.commit()

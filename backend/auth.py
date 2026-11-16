from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from joserfc import jwt
from joserfc.jwk import OctKey
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from models import Agent

# ── Password hashing (pwdlib replaces passlib) ───────────────────────────────
from pwdlib.hashers.bcrypt import BcryptHasher
pwd_hash = PasswordHash((BcryptHasher(),))


def hash_password(password: str) -> str:
    return pwd_hash.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_hash.verify(plain, hashed)


# ── JWT (joserfc replaces python-jose) ───────────────────────────────────────
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")


def _jwt_key() -> OctKey:
    return OctKey.import_key(settings.secret_key)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    payload = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    payload["exp"] = int(expire.timestamp())
    token = jwt.encode({"alg": "HS256"}, payload, _jwt_key())
    return token


def get_current_agent(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> Agent:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        decoded = jwt.decode(token, _jwt_key())
        # validate exp manually — joserfc claims.validate() needs a registry
        import time
        exp = decoded.claims.get("exp")
        if exp and int(exp) < int(time.time()):
            raise ValueError("Token expired")
        agent_id: str = decoded.claims.get("sub")
        if agent_id is None:
            raise ValueError("No sub")
    except Exception:
        raise credentials_exc

    agent = db.get(Agent, agent_id)
    if agent is None or not agent.is_active:
        raise credentials_exc
    return agent

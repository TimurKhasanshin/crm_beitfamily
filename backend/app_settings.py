"""Доступ к системным настройкам (одна строка id=1, создаётся при первом обращении)."""
from sqlalchemy.orm import Session

from models import Setting


def get_settings(db: Session) -> Setting:
    s = db.get(Setting, 1)
    if not s:
        s = Setting(id=1)
        db.add(s)
        db.commit()
        db.refresh(s)
    return s

import re
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app_settings import get_settings
from auth import get_current_agent
from database import get_db
from models import Agent, Client, Task
from schemas import TaskCreate, TaskOut, TaskUpdate

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _enrich(t: Task) -> dict:
    d = {c.name: getattr(t, c.name) for c in t.__table__.columns}
    d["client_name"] = t.client.name if t.client else None
    d["property_address"] = t.property.address if t.property else None
    return d


def _month_day(s: Optional[str]):
    """Извлечь (месяц, день) из даты рождения (YYYY-MM-DD или DD.MM.YYYY)."""
    s = (s or "").strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return int(m.group(2)), int(m.group(3))
    m = re.match(r"^(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{2,4})", s)
    if m:
        return int(m.group(2)), int(m.group(1))
    return None


def _bday_task(agent: Agent, c: Client, kind: str) -> dict:
    """kind: 'day' — сам ДР, 'prep' — заблаговременное напоминание."""
    is_day = kind == "day"
    return {
        "id": f"b{kind}-{c.id}",
        "agent_id": agent.id,
        "title": ("Поздравить с Днём рождения" if is_day else "Подготовиться к поздравлению клиента"),
        "priority": "high",
        "due_date": None,
        "is_done": False,
        "notes": None,
        "client_id": c.id,
        "client_name": c.name,
        "property_id": None,
        "property_address": None,
        "showing_id": None,
        "created_at": datetime.utcnow(),
        "is_birthday": True,
        "birthday_kind": "birthday" if is_day else "prep",
    }


def _birthday_tasks(db: Session, agent: Agent, on_date: date, reminder_days: int) -> list[dict]:
    """Виртуальные задачи о ДР: сам день + заблаговременное напоминание за N дней."""
    out: list[dict] = []
    clients = (
        db.query(Client)
        .filter(Client.agent_id == agent.id, Client.birth_date.isnot(None))
        .all()
    )
    prep_target = on_date + timedelta(days=reminder_days) if reminder_days and reminder_days > 0 else None
    for c in clients:
        md = _month_day(c.birth_date)
        if not md:
            continue
        if md == (on_date.month, on_date.day):
            out.append(_bday_task(agent, c, "day"))
        elif prep_target and md == (prep_target.month, prep_target.day):
            out.append(_bday_task(agent, c, "prep"))
    return out


@router.get("/", response_model=list[TaskOut])
def list_tasks(
    is_done: Optional[bool] = Query(None, description="false = open, true = completed"),
    priority: Optional[str] = Query(None, description="high | normal | low"),
    on_date: Optional[date] = Query(None, description="Tasks due on date (YYYY-MM-DD)"),
    client_id: Optional[str] = Query(None),
    property_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    q = db.query(Task)
    # По конкретному клиенту админ/менеджер видят все задачи (включая историю
    # событий, которые заведены на администратора). В остальных случаях — свои.
    privileged = agent.role in ("admin", "manager")
    if not (client_id and privileged):
        q = q.filter(Task.agent_id == agent.id)

    if is_done is not None:
        q = q.filter(Task.is_done == is_done)
    if priority:
        q = q.filter(Task.priority == priority)
    if on_date:
        q = q.filter(
            Task.due_date >= f"{on_date} 00:00:00",
            Task.due_date <= f"{on_date} 23:59:59",
        )
    if client_id:
        q = q.filter(Task.client_id == client_id)
    if property_id:
        q = q.filter(Task.property_id == property_id)

    # Open tasks first, then by due_date asc, priority (high first)
    tasks = q.order_by(Task.is_done.asc(), Task.due_date.asc()).all()
    result = [_enrich(t) for t in tasks]

    # Виртуальные напоминания о ДР — только при запросе задач на конкретную дату
    if on_date and is_done is not True:
        days = get_settings(db).birthday_reminder_days or 0
        result = _birthday_tasks(db, agent, on_date, days) + result
    return result


@router.post("/", response_model=TaskOut, status_code=201)
def create_task(
    data: TaskCreate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    task = Task(**data.model_dump(), agent_id=agent.id)
    db.add(task)
    db.commit()
    db.refresh(task)
    return _enrich(task)


@router.get("/{task_id}", response_model=TaskOut)
def get_task(
    task_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    task = db.query(Task).filter(
        Task.id == task_id, Task.agent_id == agent.id
    ).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return _enrich(task)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: str,
    data: TaskUpdate,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    task = db.query(Task).filter(
        Task.id == task_id, Task.agent_id == agent.id
    ).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(task, field, value)
    db.commit()
    db.refresh(task)
    return _enrich(task)


@router.delete("/{task_id}", status_code=204)
def delete_task(
    task_id: str,
    db: Session = Depends(get_db),
    agent: Agent = Depends(get_current_agent),
):
    task = db.query(Task).filter(
        Task.id == task_id, Task.agent_id == agent.id
    ).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    db.delete(task)
    db.commit()

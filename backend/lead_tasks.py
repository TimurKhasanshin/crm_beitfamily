#!/usr/bin/env python3
"""
lead_tasks.py — генератор авто-задач (запускается по cron).

Создаёт записи Task по четырём триггерам, пороги берутся из настроек (Setting):
  1. Непринятый лид      — status="new" дольше settings.lead_unaccepted_hours часов.
  2. Просроченный лид     — в работе, но без активности дольше lead_overdue_days дней.
  3. Напоминание о показе — показ назначен в ближайшие showing_reminder_hours часов.
  4. Окончание аренды     — договор заканчивается в ближайшие lease_reminder_days дней.

Идемпотентность: у каждой авто-задачи есть source_ref ("auto:<тип>:<id>").
Повторный запуск не плодит дубли — если НЕвыполненная задача с таким ключом уже
есть, новая не создаётся. Если агент выполнил задачу (is_done=True), а условие
снова наступило — создаётся новая (например, лид опять «просрочен»).

Ответственный за задачу: ответственный сущности, иначе — администратор (Елена).

Запуск (из backend, venv активен):  python lead_tasks.py
Cron (пример, каждый час):  0 * * * * cd /home/beitfam1/crm/backend && ../venv/bin/python lead_tasks.py
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from database import engine
from models import Agent, Lease, Lead, Property, Setting, Showing, Task


def _addr(p: Property | None) -> str:
    if not p:
        return "объект"
    return p.address_he or p.address or p.title or "объект"


def _parse_date(s: str | None) -> datetime | None:
    """Парсит ISO-строку даты/даты-времени из текстовых полей (Lease.end_date)."""
    if not s:
        return None
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:19] if "T" in s else s, fmt)
        except ValueError:
            continue
    return None


def run_tasks():
    print("🔔 Генерация авто-задач по лидам/показам/договорам…")
    now = datetime.utcnow()
    created = 0

    with Session(engine) as db:
        st = db.get(Setting, 1)
        if st is None:
            st = Setting(id=1)
            db.add(st)
            db.commit()

        admin = (
            db.query(Agent).filter(Agent.role == "admin").first()
            or db.query(Agent).first()
        )
        admin_id = admin.id if admin else None

        # кэш существующих НЕвыполненных авто-задач по ключу
        open_refs = {
            t.source_ref
            for t in db.query(Task).filter(
                Task.source_ref.isnot(None), Task.is_done == False  # noqa: E712
            ).all()
        }

        def add_task(ref: str, agent_id: str | None, title: str,
                     priority: str = "normal", due: datetime | None = None,
                     lead_id: str | None = None, client_id: str | None = None,
                     property_id: str | None = None, showing_id: str | None = None):
            nonlocal created
            if ref in open_refs:
                return
            aid = agent_id or admin_id
            if not aid:
                return  # некому назначить
            db.add(Task(
                agent_id=aid, title=title, priority=priority, due_date=due,
                source_ref=ref, lead_id=lead_id, client_id=client_id,
                property_id=property_id, showing_id=showing_id,
            ))
            open_refs.add(ref)
            created += 1

        # ── 1. Непринятые лиды ────────────────────────────────────────────────
        cutoff_unacc = now - timedelta(hours=st.lead_unaccepted_hours)
        for ld in db.query(Lead).filter(
            Lead.status == "new", Lead.created_at <= cutoff_unacc
        ).all():
            who = ld.name or (ld.client.name if ld.client else "без имени")
            add_task(
                ref=f"auto:unaccepted:{ld.id}", agent_id=ld.agent_id,
                title=f"Непринятый лид: {who}", priority="high",
                lead_id=ld.id, client_id=ld.client_id,
            )

        # ── 2. Просроченные лиды (в работе, без активности) ───────────────────
        cutoff_over = now - timedelta(days=st.lead_overdue_days)
        active_statuses = ("accepted", "in_progress", "waiting")
        for ld in db.query(Lead).filter(
            Lead.status.in_(active_statuses), Lead.last_activity_at <= cutoff_over
        ).all():
            who = ld.name or (ld.client.name if ld.client else "без имени")
            add_task(
                ref=f"auto:overdue:{ld.id}", agent_id=ld.agent_id,
                title=f"Просроченный лид: {who} — нет активности", priority="high",
                lead_id=ld.id, client_id=ld.client_id,
            )

        # ── 3. Напоминания о показах (ближайшие N часов) ──────────────────────
        soon = now + timedelta(hours=st.showing_reminder_hours)
        for sh in db.query(Showing).filter(
            Showing.status.in_(("pending", "confirmed")),
            Showing.scheduled_at > now, Showing.scheduled_at <= soon,
        ).all():
            add_task(
                ref=f"auto:showing:{sh.id}", agent_id=sh.agent_id,
                title=f"Скоро показ: {_addr(sh.property)}", priority="high",
                due=sh.scheduled_at, client_id=sh.client_id,
                property_id=sh.property_id, showing_id=sh.id,
            )

        # ── 4. Окончание аренды (ближайшие N дней) ────────────────────────────
        lease_cut = now + timedelta(days=st.lease_reminder_days)
        for ls in db.query(Lease).filter(Lease.status == "active").all():
            end = _parse_date(ls.end_date)
            if not end or end < now or end > lease_cut:
                continue
            add_task(
                ref=f"auto:lease_end:{ls.id}", agent_id=ls.agent_id,
                title=f"Заканчивается аренда: {_addr(ls.property)} ({ls.end_date})",
                priority="normal", due=end,
                property_id=ls.property_id, client_id=ls.tenant_id,
            )

        # ── 5. Напоминания о будущих событиях (ближайшие N дней) ──────────────
        # События из 1С заведены как задачи (source_ref="event1c:…"). За
        # settings.event_reminder_days до даты открытого события ставим напоминание.
        ev_cut = now + timedelta(days=st.event_reminder_days)
        for ev in db.query(Task).filter(
            Task.source_ref.like("event1c:%"),
            Task.is_done == False,                      # noqa: E712
            Task.due_date.isnot(None),
            Task.due_date > now, Task.due_date <= ev_cut,
        ).all():
            add_task(
                ref=f"auto:event:{ev.id}", agent_id=ev.agent_id,
                title=f"Скоро событие: {ev.title}", priority="high",
                due=ev.due_date, client_id=ev.client_id,
            )

        db.commit()

    print(f"✅ Авто-задачи: создано {created}")


if __name__ == "__main__":
    run_tasks()

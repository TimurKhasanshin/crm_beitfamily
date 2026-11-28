#!/usr/bin/env python3
"""
import_mail_leads.py — приём заявок с сайта из почты (IMAP) → лиды.

Заявка с сайта приходит на info@ письмом:
    Тема: Новая заявка
    Имя: ...
    Телефон: ...
    Email: ...

Логика:
  • подключаемся к ящику ТОЛЬКО на чтение (readonly) — флаги не трогаем,
    чтобы не мешать 1С, которая читает тот же ящик;
  • фильтр: отправитель = settings.lead_mail_from, тема = settings.lead_mail_subject;
  • дедуп по Message-ID (Lead.source_ref = "mail:<id>");
  • создаём Lead (источник = site) и Client (дедуп по телефону/почте).

Запуск (из backend, venv активен):  python import_mail_leads.py
"""
from __future__ import annotations

import email
import imaplib
import re
from email.header import decode_header

from sqlalchemy.orm import Session

from config import settings
from database import engine
from models import Agent, Client, Lead

if not settings.imap_user or not settings.imap_pass:
    raise SystemExit("Не заданы IMAP_USER / IMAP_PASS в backend/.env")


def _decode(s) -> str:
    if not s:
        return ""
    parts = decode_header(s)
    out = []
    for text, enc in parts:
        if isinstance(text, bytes):
            out.append(text.decode(enc or "utf-8", "ignore"))
        else:
            out.append(text)
    return "".join(out)


def _body_text(msg) -> str:
    """Возвращает текстовое тело письма (text/plain, иначе html без тегов)."""
    plain, html = "", ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if part.get("Content-Disposition", "").startswith("attachment"):
                continue
            try:
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                charset = part.get_content_charset() or "utf-8"
                text = payload.decode(charset, "ignore")
            except Exception:  # noqa: BLE001
                continue
            if ctype == "text/plain":
                plain += text
            elif ctype == "text/html":
                html += text
    else:
        try:
            payload = msg.get_payload(decode=True)
            charset = msg.get_content_charset() or "utf-8"
            plain = payload.decode(charset, "ignore") if payload else ""
        except Exception:  # noqa: BLE001
            plain = ""
    if plain.strip():
        return plain
    # html → текст
    html = re.sub(r"<br\s*/?>", "\n", html, flags=re.I)
    html = re.sub(r"<[^>]+>", " ", html)
    return html


# Контактные поля — попадают в собственные колонки лида.
_LABELS = {
    "name":  r"(?:Имя|Name|שם)",
    "phone": r"(?:Телефон|Phone|טלפון|Тел)",
    "email": r"(?:Email|E-?mail|Почта|מייל|אימייל)",
}

# Ярлыки контактных полей — не дублируем их в «ответы заявки».
_CONTACT_RE = re.compile(
    r"^\s*(?:Имя|Name|שם|Телефон|Phone|טלפון|Тел|Email|E-?mail|Почта|מייל|אימייל)\s*[:\-]",
    re.I,
)

# Строки, которые не нужно тащить в лид (служебный «мусор» формы/письма).
_SKIP_RE = re.compile(
    r"(политик\w* конфиденциальн|privacy polic|מדיניות הפרטיות|"
    r"отправляя заявку|подобрать вариант|unsubscribe|отписаться)",
    re.I,
)

# Коды формы в человекочитаемый вид (в письме приходит, напр., «Тип сделки: buy»).
_DEAL_LABEL_RE = re.compile(r"^(Тип сделки|Deal type|סוג עסקה)\s*[:\-]\s*(.+)$", re.I)
_DEAL_VALUES = {
    "buy": "Покупка", "purchase": "Покупка",
    "sale": "Продажа", "sell": "Продажа",
    "rent": "Аренда", "rental": "Аренда", "lease": "Аренда",
}
# Код формы → тип лида (заявка с сайта = клиент хочет купить/снять).
_DEAL_KIND = {
    "buy": "buy", "purchase": "buy", "покупка": "buy",
    "rent": "rent_in", "rental": "rent_in", "lease": "rent_in",
    "аренда": "rent_in", "снять": "rent_in",
    "sale": "sell", "sell": "sell", "продажа": "sell",
    "сдать": "rent_out",
}


def _humanize_line(line: str) -> str:
    """Переводит коды значений формы в читаемый вид (пока — тип сделки)."""
    m = _DEAL_LABEL_RE.match(line)
    if m:
        val = m.group(2).strip()
        human = _DEAL_VALUES.get(val.lower())
        if human:
            return f"{m.group(1)}: {human}"
    return line


def parse_lead(body: str) -> dict:
    """
    Разбирает письмо-заявку с сайта.

    Возвращает:
      name / phone / email — для колонок лида;
      answers — всё остальное содержимое формы одним читаемым блоком
                (бюджет, комнаты, тип сделки, параметры/галочки, описание…).
    """
    data: dict = {}

    # 1) контактные поля в собственные колонки
    for field, label in _LABELS.items():
        m = re.search(label + r"\s*[:\-]\s*(.+)", body, re.I)
        if m:
            data[field] = m.group(1).strip().split("\n")[0].strip()

    # 1a) тип лида из «Тип сделки: …»
    for ln in body.splitlines():
        md = _DEAL_LABEL_RE.match(ln.strip())
        if md:
            kind = _DEAL_KIND.get(md.group(2).strip().lower())
            if kind:
                data["deal_kind"] = kind
            break

    # 2) всё остальное содержимое заявки → answers (ничего не теряем)
    detail_lines: list[str] = []
    seen: set[str] = set()
    for raw in body.splitlines():
        line = raw.strip()
        # нормализуем неразрывные пробелы и повторяющиеся разделители
        line = line.replace("\xa0", " ")
        line = re.sub(r"[ \t]{2,}", " ", line).strip()
        if not line:
            continue
        if _CONTACT_RE.match(line):   # имя/телефон/почта уже в колонках
            continue
        if _SKIP_RE.search(line):     # служебные строки
            continue
        key = line.lower()
        if key in seen:               # дедуп одинаковых строк
            continue
        seen.add(key)
        detail_lines.append(_humanize_line(line))

    if detail_lines:
        data["answers"] = "\n".join(detail_lines)

    return data


def _norm_phone(p: str) -> str:
    return re.sub(r"\D", "", p or "")


def run_import():
    print("📨 Приём заявок из почты…")
    srv = imaplib.IMAP4_SSL(settings.imap_host, settings.imap_port) if settings.imap_ssl \
        else imaplib.IMAP4(settings.imap_host, settings.imap_port)
    srv.login(settings.imap_user, settings.imap_pass)
    srv.select(settings.imap_folder, readonly=True)   # только чтение

    typ, data = srv.search(None, 'FROM', f'"{settings.lead_mail_from}"')
    ids = data[0].split() if data and data[0] else []
    print(f"   Писем от {settings.lead_mail_from}: {len(ids)}")

    created = skipped = enriched = 0
    with Session(engine) as db:
        admin = db.query(Agent).filter(Agent.role == "admin").first() or db.query(Agent).first()
        for num in ids:
            typ, mdata = srv.fetch(num, "(RFC822)")
            if typ != "OK" or not mdata or not mdata[0]:
                continue
            msg = email.message_from_bytes(mdata[0][1])

            subject = _decode(msg.get("Subject"))
            if settings.lead_mail_subject.lower() not in subject.lower():
                continue  # не заявка

            msg_id = (msg.get("Message-ID") or "").strip()
            src_ref = f"mail:{msg_id}" if msg_id else None
            existing = (
                db.query(Lead).filter(Lead.source_ref == src_ref).first()
                if src_ref else None
            )
            if existing:
                # лид уже есть; если содержимого заявки/типа не было — дозаполняем
                if not (existing.answers or "").strip() or not existing.deal_kind:
                    fields = parse_lead(_body_text(msg))
                    touched = False
                    if fields.get("answers") and not (existing.answers or "").strip():
                        existing.answers = fields["answers"]
                        touched = True
                    if fields.get("deal_kind") and not existing.deal_kind:
                        existing.deal_kind = fields["deal_kind"]
                        touched = True
                    if touched:
                        enriched += 1
                    else:
                        skipped += 1
                else:
                    skipped += 1
                continue

            fields = parse_lead(_body_text(msg))
            name = fields.get("name") or "Заявка с сайта"
            phone = fields.get("phone")
            email_addr = fields.get("email")

            # дедуп/привязка клиента
            client = None
            if phone:
                np = _norm_phone(phone)
                for c in db.query(Client).filter(Client.phone.isnot(None)).all():
                    if _norm_phone(c.phone) == np and np:
                        client = c
                        break
            if not client and email_addr:
                client = db.query(Client).filter(Client.email == email_addr).first()

            agent_id = client.agent_id if client and client.agent_id else None

            lead = Lead(
                client_id=client.id if client else None,
                agent_id=agent_id,
                name=name, phone=phone, email=email_addr,
                source="site", status="new",
                deal_kind=fields.get("deal_kind"),
                answers=fields.get("answers"),
                source_ref=src_ref,
            )
            db.add(lead)
            created += 1

        db.commit()

    try:
        srv.logout()
    except Exception:  # noqa: BLE001
        pass
    print(
        f"✅ Заявки из почты: добавлено {created}, "
        f"дозаполнено {enriched}, пропущено (уже были) {skipped}"
    )


if __name__ == "__main__":
    run_import()

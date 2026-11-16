"""
import_nelidov.py — импорт архива договоров аренды (файл «Нелидов АРХИВ .csv»)
в Beit CRM по модели «Договор аренды» (Lease).

Что делает для каждой строки:
  • создаёт/находит объект (Property)  — аренда, город Нагария, статус off_market;
  • создаёт/находит арендодателя (Client, тип seller) и арендатора (Client, тип renter);
  • создаёт/обновляет договор (Lease) со сроками, ссылкой на скан и статусом archived.

Идемпотентность: договоры привязаны к source_ref («nelidov:<строка>»),
повторный запуск обновляет существующие записи, а не плодит дубли.
Объекты дедуплицируются по адресу, клиенты — по (имя + телефон + тип).

Запуск (из папки backend, с активированным venv):
    python import_nelidov.py "путь/к/Нелидов АРХИВ .csv"
Если путь не указан — ищется файл «Нелидов АРХИВ .csv» рядом со скриптом.
"""
import csv
import io
import os
import re
import sys

from database import Base, SessionLocal, engine
from models import Agent, Client, Lease, Property

# Город (по условию — все объекты в Нагарии)
CITY_EN = "Nahariya"
CITY_RU = "Нагария"
CITY_HE = "נהריה"

DEFAULT_FILE = "Нелидов АРХИВ .csv"


def norm(v):
    """Схлопнуть пробелы/переводы строк; несколько телефонов → через ' / '."""
    if v is None:
        return ""
    v = str(v).replace("\r", "\n")
    parts = [p.strip() for p in v.split("\n") if p.strip()]
    return " / ".join(parts)


def to_iso(v):
    """DD.MM.YYYY → YYYY-MM-DD. Иначе вернуть очищенное значение или None."""
    v = norm(v).split(" / ")[0].strip()
    if not v:
        return None
    m = re.match(r"^(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{2,4})$", v)
    if m:
        d, mo, y = m.groups()
        if len(y) == 2:
            y = "20" + y
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    return v


def to_float(v):
    v = norm(v).replace(",", ".")
    v = re.sub(r"[^\d.]", "", v)
    try:
        return float(v) if v else None
    except ValueError:
        return None


def to_int(v):
    v = re.sub(r"[^\d]", "", norm(v))
    try:
        return int(v) if v else None
    except ValueError:
        return None


def load_rows(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SystemExit("Не удалось определить кодировку файла")
    rows = list(csv.reader(io.StringIO(text), delimiter=";"))
    header = rows[0]
    idx = {h.strip(): i for i, h in enumerate(header) if h.strip()}
    data = [r for r in rows[1:] if any(c.strip() for c in r)]
    return idx, data


def cell(row, idx, name):
    i = idx.get(name)
    if i is None or i >= len(row):
        return ""
    return row[i]


def get_or_create_client(db, agent_id, name, phone, ctype, id_number, cache):
    name = norm(name)
    if not name:
        return None
    phone = norm(phone)
    key = (name.lower(), phone, ctype)
    if key in cache:
        return cache[key]
    client = (
        db.query(Client)
        .filter(Client.agent_id == agent_id, Client.name == name, Client.client_type == ctype)
        .first()
    )
    if not client:
        note = f"ТЗ: {norm(id_number)}" if norm(id_number) else None
        client = Client(
            agent_id=agent_id,
            name=name,
            phone=phone or None,
            client_type=ctype,
            city_preference=CITY_RU,
            notes=note,
        )
        db.add(client)
        db.flush()
    cache[key] = client
    return client


def get_or_create_property(db, agent_id, full_addr, rooms, floor, price, move_in, cache):
    if full_addr in cache:
        return cache[full_addr]
    prop = (
        db.query(Property)
        .filter(Property.agent_id == agent_id, Property.address_he == full_addr)
        .first()
    )
    if not prop:
        prop = Property(
            agent_id=agent_id,
            title=full_addr,
            deal_type="rent",
            status="off_market",         # архивный объект
            address=full_addr,
            address_he=full_addr,
            city=CITY_EN,
            city_ru=CITY_RU,
            city_he=CITY_HE,
            price=price if price is not None else 0.0,
            price_currency="ILS",
            rooms=rooms,
            floor=floor,
            entry_date=move_in,
            is_with_broker=True,
        )
        db.add(prop)
        db.flush()
    cache[full_addr] = prop
    return prop


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), DEFAULT_FILE)
    if not os.path.exists(path):
        raise SystemExit(f"Файл не найден: {path}\nУкажите путь: python import_nelidov.py \"путь/к/файлу.csv\"")

    # На случай первого запуска — создаём таблицу leases (и прочие, если их нет)
    Base.metadata.create_all(bind=engine)

    idx, data = load_rows(path)
    print(f"📥 Загружено строк данных: {len(data)}")

    db = SessionLocal()
    try:
        agent = (
            db.query(Agent).filter(Agent.role == "admin").first()
            or db.query(Agent).order_by(Agent.created_at.asc()).first()
        )
        if not agent:
            raise SystemExit("В базе нет ни одного агента — сначала запустите seed.py")

        prop_cache, client_cache = {}, {}
        stat = {"prop_new": 0, "lease_new": 0, "lease_upd": 0, "skipped": 0}
        props_before = db.query(Property).count()

        for n, row in enumerate(data, start=1):
            street = norm(cell(row, idx, "адрес"))
            if not street:
                stat["skipped"] += 1
                continue
            apt = norm(cell(row, idx, "номер_кв"))
            full_addr = f"{street}, דירה {apt}" if apt else street

            price = to_float(cell(row, idx, "Цена"))
            rooms = to_int(cell(row, idx, "Комн"))
            floor = to_int(cell(row, idx, "Эт"))
            move_in = to_iso(cell(row, idx, "Дата_вселения"))

            before = len(prop_cache)
            prop = get_or_create_property(db, agent.id, full_addr, rooms, floor, price, move_in, prop_cache)

            landlord = get_or_create_client(
                db, agent.id, cell(row, idx, "Имя_хозяина"), cell(row, idx, "Тел_хоз"),
                "seller", cell(row, idx, "ТЗ_хоз"), client_cache,
            )
            tenant = get_or_create_client(
                db, agent.id, cell(row, idx, "Имя_арен"), cell(row, idx, "Тел_аренд"),
                "renter", cell(row, idx, "ТЗ_аренд"), client_cache,
            )

            contract_url = norm(cell(row, idx, "Договор"))
            if not contract_url.lower().startswith("http"):
                contract_url = None

            # Заметки: колонки «מתווך» и «Фото» на деле содержат комментарии/ответственного
            extra = []
            note_col = norm(cell(row, idx, "מתווך"))
            who_col = norm(cell(row, idx, "Фото"))
            src_id = norm(cell(row, idx, "ID"))
            if note_col:
                extra.append(f"Заметка: {note_col}")
            if who_col:
                extra.append(f"Вёл: {who_col}")
            if src_id:
                extra.append(f"Архивный ID: {src_id}")
            notes = " · ".join(extra) or None

            source_ref = f"nelidov:{n}"
            lease = db.query(Lease).filter(Lease.source_ref == source_ref).first()
            is_new = lease is None
            if is_new:
                lease = Lease(source_ref=source_ref)
                db.add(lease)

            lease.agent_id = agent.id
            lease.property_id = prop.id
            lease.landlord_id = landlord.id if landlord else None
            lease.tenant_id = tenant.id if tenant else None
            lease.rent_price = price
            lease.landlord_id_number = norm(cell(row, idx, "ТЗ_хоз")) or None
            lease.tenant_id_number = norm(cell(row, idx, "ТЗ_аренд")) or None
            lease.contract_date = to_iso(cell(row, idx, "Дата_договора"))
            lease.move_in_date = move_in
            lease.end_date = to_iso(cell(row, idx, "Конец_дог"))
            lease.reminder_date = to_iso(cell(row, idx, "Дата_звонка"))
            lease.contract_url = contract_url
            lease.status = "archived"
            lease.notes = notes

            if len(prop_cache) > before:
                stat["prop_new"] += 1
            stat["lease_new" if is_new else "lease_upd"] += 1

        db.commit()

        props_after = db.query(Property).count()
        print("\n✅ Импорт завершён")
        print(f"   Объектов создано:      {stat['prop_new']} (в базе всего: {props_after}, было: {props_before})")
        print(f"   Клиентов в базе:       {db.query(Client).count()}")
        print(f"   Договоров создано:     {stat['lease_new']}")
        print(f"   Договоров обновлено:   {stat['lease_upd']}")
        if stat["skipped"]:
            print(f"   Пропущено (без адреса): {stat['skipped']}")
    finally:
        db.close()


if __name__ == "__main__":
    main()

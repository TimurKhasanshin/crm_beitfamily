"""
Run once to populate the DB with sample data matching the prototype.
    python seed.py
"""
from datetime import datetime, timedelta

from database import SessionLocal, engine
from models import Agent, Base, Client, Property, Showing
from auth import hash_password

import os as _os
import secrets as _secrets

# Пароли стартовых учёток НЕ хранятся в коде: берутся из env
# (SEED_ADMIN_PASSWORD / SEED_AGENT_PASSWORD), иначе генерируются случайно
# и печатаются в конце — сохраните их.
_ADMIN_PW = _os.getenv("SEED_ADMIN_PASSWORD") or _secrets.token_urlsafe(9)
_AGENT_PW = _os.getenv("SEED_AGENT_PASSWORD") or _secrets.token_urlsafe(9)

Base.metadata.create_all(bind=engine)

db = SessionLocal()

# ── Admin user ───────────────────────────────────────────────────────────────
admin = Agent(
    name="Администратор",
    email="support@digitalev.cloud",
    hashed_password=hash_password(_ADMIN_PW),
    company="Beit CRM",
    role="admin",
)
db.add(admin)
db.flush()

# ── Agent ────────────────────────────────────────────────────────────────────
agent = Agent(
    name="Давид Кац",
    email="d.katz@digitalev.cloud",
    phone="073-753-3768",
    hashed_password=hash_password(_AGENT_PW),
    company="Beit CRM",
    role="agent",
    experience_years=10,
    preferred_address_lang="en",
    avatar_url=None,
)
db.add(agent)
db.flush()

# ── Properties ───────────────────────────────────────────────────────────────
p1 = Property(
    agent_id=agent.id,
    title="דופלקס למכירה — ש בן ציון 40, רחובות",
    property_type="duplex",
    deal_type="sale",
    status="active",
    address="Ben Zion 40",
    address_ru="ул. Бен Цион 40",
    address_he="ש בן ציון 40",
    city="Rehovot",
    city_ru="Рехово",
    city_he="רחובות",
    neighborhood="צפון מערב העיר",
    price=4_240_000,
    price_per_sqm=15_252,
    arnona=1_350,
    vaad_bayit=350,
    area_sqm=153,
    garden_sqm=125,
    rooms=5,
    bathrooms=2,
    floor=1,
    total_floors=5,
    year_built=1998,
    condition="renovated",
    has_elevator=True,
    has_parking=True,
    has_storage=True,
    has_mamad=True,
    has_balcony=True,
    has_garden=True,
    has_ac=True,
    furniture="full",
    entry_date="flexible",
    is_exclusive=False,
    is_with_broker=False,
    description=(
        "דירה מתאימה רק למי שיודע למקסם שטח: באיזור מספר 1 ברחובות, דירת גן דופלקס. "
        "5 חדרים, 153 מ\"ר, + חצר ענקית של 125 מ\"ר שמקנה תחושת וילה. "
        "יש אפשרות לסגירת חורף בחצר על 32 מטרים רבועים, חניה מקורה ומחסן 4.5 מ\"ר. "
        "בנין בוטיק עכשוי. דירה מוארת ושקטה. חלוקת דירה מצוינת."
    ),
    photo_urls=(
        "https://images2.madlan.co.il/t:nonce:v=2;resize:height=800/bulletins/3-21e4048e-c6d4-4fc6-9e5e-89d5174fa1f6.jpg,"
        "https://images2.madlan.co.il/t:nonce:v=2;resize:height=800/bulletins/1-cc9a2f8b-5fa2-4431-bc8d-8ed549f3072b.jpg,"
        "https://images2.madlan.co.il/t:nonce:v=2;resize:height=800/bulletins/7-6bd6aa06-596a-42ff-b2e1-a315c82a20f9.jpg,"
        "https://images2.madlan.co.il/t:nonce:v=2;resize:height=800/bulletins/2_4-4a850ce3-9d59-4cf4-9408-691c4f44095e.jpg,"
        "https://images2.madlan.co.il/t:nonce:v=2;resize:height=800/bulletins/12-6eaec5a5-381d-4d33-b064-0a0350af0049.jpg"
    ),
)
p2 = Property(
    agent_id=agent.id,
    title="3-комнатная на бульваре",
    deal_type="rent",
    status="active",
    address="Ben Gurion Blvd 44",
    address_ru="бул. Бен Гурион 44",
    address_he="שד׳ בן גוריון 44",
    city="Netanya",
    city_ru="Нетания",
    city_he="נתניה",
    price=4_500,
    area_sqm=90,
    rooms=3,
    bathrooms=1,
    floor=3,
    total_floors=8,
    has_elevator=True,
)
p3 = Property(
    agent_id=agent.id,
    title="Просторная квартира, центр",
    deal_type="sale",
    status="active",
    address="Herzl St 22",
    address_ru="ул. Герцль 22",
    address_he="רחוב הרצל 22",
    city="Rishon LeZion",
    city_ru="Ришон-ле-Цион",
    city_he="ראשון לציון",
    price=3_200_000,
    area_sqm=145,
    rooms=5,
    bathrooms=2,
    floor=4,
    total_floors=10,
    has_elevator=True,
    has_parking=True,
)
db.add_all([p1, p2, p3])
db.flush()

# ── Clients ──────────────────────────────────────────────────────────────────
c1 = Client(agent_id=agent.id, name="Ури Коэн",       phone="+972501234567", client_type="buyer",  budget_max=1_800_000, rooms_needed=3, city_preference="Нагария")
c2 = Client(agent_id=agent.id, name="Михаль Леви",    phone="+972502345678", client_type="renter", budget_max=5_000,     rooms_needed=3)
c3 = Client(agent_id=agent.id, name="Авив Бен-Давид", phone="+972503456789", client_type="seller")
c4 = Client(agent_id=agent.id, name="Рина Шапиро",    phone="+972504567890", client_type="buyer",  budget_max=1_800_000, rooms_needed=3)
c5 = Client(agent_id=agent.id, name="Нир Голан",      phone="+972505678901", client_type="buyer",  budget_max=4_000_000, notes="Инвестиции")
db.add_all([c1, c2, c3, c4, c5])
db.flush()

# ── Showings ─────────────────────────────────────────────────────────────────
today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
db.add_all([
    Showing(agent_id=agent.id, property_id=p1.id, client_id=c1.id, scheduled_at=today + timedelta(hours=11),    status="confirmed"),
    Showing(agent_id=agent.id, property_id=p2.id, client_id=c2.id, scheduled_at=today + timedelta(hours=13, minutes=30), status="pending"),
    Showing(agent_id=agent.id, property_id=p1.id, client_id=c5.id, scheduled_at=today + timedelta(hours=15, minutes=30), status="confirmed"),
    Showing(agent_id=agent.id, property_id=p3.id, client_id=c4.id, scheduled_at=today + timedelta(hours=17),    status="pending"),
])
db.flush()

# ── Tasks ─────────────────────────────────────────────────────────────────────
from models import Task

db.add_all([
    Task(
        agent_id=agent.id,
        title="Показ — ש בן ציון 40, רחובות",
        priority="normal",
        due_date=today + timedelta(hours=11),
        client_id=c1.id,
        property_id=p1.id,
    ),
    Task(
        agent_id=agent.id,
        title="Договор с Коэном Ури",
        priority="low",
        due_date=today + timedelta(hours=14, minutes=30),
        client_id=c1.id,
    ),
    Task(
        agent_id=agent.id,
        title="Загрузить фото нового объекта",
        priority="high",
        due_date=today,
        property_id=p2.id,
    ),
])

db.commit()
db.close()
print("✅  Seed complete.")
print(f"    Admin: support@digitalev.cloud / {_ADMIN_PW}")
print(f"    Agent: d.katz@digitalev.cloud / {_AGENT_PW}")
print("    ⚠️  Сохраните пароли и смените их после первого входа.")

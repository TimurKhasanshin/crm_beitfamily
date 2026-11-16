# Beit CRM — CRM для агентства недвижимости

## Описание

CRM-система для израильского агентства недвижимости.  
Веб-приложение агента + панель администратора.

---

## Стек

### Backend
- **FastAPI** + **SQLAlchemy** (ORM) + **SQLite**
- **Python 3.13**, Uvicorn
- Auth: `pwdlib[bcrypt]` (BcryptHasher) + `joserfc` (JWT)
- Pydantic 2.x

### Frontend (текущий — веб)
- Vanilla JS (без фреймворков)
- Три файла: `index.html`, `app.js`, `i18n.js`, `app.css`
- Полная i18n: **RU / EN / HE** (RTL для иврита)

### Планируется
- Мобильное приложение агента на **React Native**

---

## Структура проекта

```
beit-agent/
├── backend/
│   ├── main.py              — FastAPI app, CORS, роутеры
│   ├── models.py            — SQLAlchemy модели
│   ├── schemas.py           — Pydantic схемы (in/out)
│   ├── database.py          — engine + SessionLocal
│   ├── auth.py              — JWT токены, хэширование паролей
│   ├── config.py            — настройки (SECRET_KEY и т.д.)
│   ├── seed.py              — демо-данные (3 объекта, 2 агента, клиенты, показы, задачи)
│   ├── requirements.txt
│   ├── .env.example
│   └── routers/
│       ├── auth.py          — /auth/token, /auth/me, PATCH /auth/me
│       ├── properties.py    — CRUD объектов, поиск, фильтры
│       ├── clients.py       — CRUD клиентов
│       ├── showings.py      — показы, week-dots, статусы
│       ├── tasks.py         — задачи агента
│       ├── stats.py         — статистика агента
│       └── admin.py         — admin-only эндпоинты
│
└── frontend/
    ├── admin.html           — Панель администратора (SPA, ванильный JS)
    ├── agent.html           — СТАРЫЙ прототип (не использовать!)
    └── agent/
        ├── index.html       — Приложение агента (SPA)
        ├── app.js           — Вся логика, роутинг, компоненты
        ├── i18n.js          — Переводы RU/EN/HE + applyLang()
        └── app.css          — Стили
```

---

## Модели данных

### Agent (агент/пользователь)
| Поле | Тип | Описание |
|------|-----|----------|
| id | UUID | PK |
| name | str | Имя |
| email | str | Email (логин) |
| phone | str | Телефон |
| company | str | Компания |
| role | enum | agent / manager / admin |
| experience_years | int | Стаж |
| preferred_address_lang | str | en / ru / he |
| is_active | bool | Активен |

### Property (объект недвижимости)
| Поле | Тип | Описание |
|------|-----|----------|
| id | UUID | PK |
| guid_1c | str | GUID из evERP (уникальный) |
| agent_id | UUID | FK → Agent |
| title | str | Заголовок |
| deal_type | enum | sale / rent |
| status | enum | active / sold / rented / off_market |
| address | str | Адрес EN (основной) |
| address_ru | str | Адрес RU |
| address_he | str | Адрес HE |
| city | str | Город EN |
| city_ru | str | Город RU |
| city_he | str | Город HE |
| price | float | Цена ₪ |
| rooms, bathrooms, area_sqm | int/float | Характеристики |
| floor, total_floors | int | Этаж |
| has_elevator, has_parking, has_mamad... | bool | Удобства |
| furniture | enum | none / partial / full |
| condition | enum | new / renovated / good / requires_renovation |
| arnona, vaad_bayit | float | Арнона, ваад байт ₪/мес |
| latitude, longitude | str | Координаты |
| photo_urls | str | URL фото через запятую |
| description | str | Описание |

### Client (клиент)
| Поле | Тип | Описание |
|------|-----|----------|
| id | UUID | PK |
| agent_id | UUID | FK → Agent |
| name | str | Имя |
| phone | str | Телефон |
| email | str | Email |
| client_type | enum | buyer / renter / seller |
| budget_max | float | Макс. бюджет |
| rooms_needed | int | Желаемые комнаты |
| city_preference | str | Предпочтительный город |

### Showing (показ)
| Поле | Тип | Описание |
|------|-----|----------|
| id | UUID | PK |
| property_id | UUID | FK → Property |
| client_id | UUID | FK → Client |
| agent_id | UUID | FK → Agent |
| scheduled_at | datetime | Дата и время |
| status | enum | pending / confirmed / done / cancelled |
| notes | str | Заметки |

### Task (задача)
| Поле | Тип | Описание |
|------|-----|----------|
| id | UUID | PK |
| agent_id | UUID | FK → Agent |
| client_id | UUID | FK → Client (опц.) |
| property_id | UUID | FK → Property (опц.) |
| showing_id | UUID | FK → Showing (опц.) |
| title | str | Название |
| priority | enum | low / normal / high |
| due_date | datetime | Срок |
| is_done | bool | Выполнена |
| notes | str | Заметки |

---

## API эндпоинты

### Auth
- `POST /auth/token` — логин (OAuth2 form), возвращает JWT
- `GET /auth/me` — текущий агент
- `PATCH /auth/me` — обновить профиль (в т.ч. preferred_address_lang)

### Properties
- `GET /properties/` — список (фильтры: deal_type, status, q, sort_by, limit, skip)
- `GET /properties/{id}` — детали
- `POST /properties/` — создать
- `PATCH /properties/{id}` — обновить
- `DELETE /properties/{id}` — удалить

### Clients
- `GET /clients/` — список (фильтры: client_type, q)
- `POST /clients/` — создать
- `PATCH /clients/{id}` — обновить
- `DELETE /clients/{id}` — удалить

### Showings
- `GET /showings/` — список (фильтры: on_date, property_id, client_id)
- `GET /showings/week-dots` — кол-во показов по дням недели (для календаря)
- `POST /showings/` — создать
- `PATCH /showings/{id}` — обновить статус/данные
- `DELETE /showings/{id}` — удалить

### Tasks
- `GET /tasks/` — список (фильтры: is_done, on_date)
- `POST /tasks/` — создать
- `PATCH /tasks/{id}` — обновить (is_done, приоритет и т.д.)
- `DELETE /tasks/{id}` — удалить

### Stats
- `GET /stats/agent` — статистика агента (всего объектов, показов, сделок, клиентов)

### Admin (role=admin)
- `GET /agents-admin/` — все агенты
- `POST /agents-admin/` — создать агента
- `PATCH /agents-admin/{id}` — обновить агента
- `GET /properties-admin/` — все объекты (все агенты)
- `POST /properties-admin/` — создать объект
- `PATCH /properties-admin/{id}` — обновить объект
- `DELETE /properties-admin/{id}` — удалить объект
- `GET /stats-admin/` — общая статистика

---

## Запуск

### Backend
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Первый запуск — создать БД и демо-данные
python seed.py

# Запуск сервера
uvicorn main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
python3 -m http.server 3000
```

### URLs
- Агент: http://localhost:3000/agent/
- Админка: http://localhost:3000/admin.html
- API docs: http://localhost:8000/docs

### Тестовые данные (seed)
| Email | Пароль | Роль |
|-------|--------|------|
| d.katz@digitalev.cloud | beit1234 | agent |
| admin@digitalev.cloud | admin1234 | admin |

---

## i18n архитектура (фронтенд)

- **`i18n.js`**: словари `TRANSLATIONS` (ru/en/he), функции `t(key)`, `setLang(lang)`, `applyLang()`
- Язык сохраняется в `localStorage` (`bf_lang`), дефолт — RU
- RTL включается автоматически для иврита
- Переводы в модалах применяются через `_setText(id, t(key))` при открытии (не через `querySelectorAll` — не работает на скрытых элементах)
- Язык адресов (`preferred_address_lang`) хранится на сервере в профиле агента

---

## Для React Native разработки

Backend API полностью готов. Для мобильного приложения:

1. Использовать те же эндпоинты (базовый URL меняется с localhost на продакшн)
2. JWT токен хранить в `SecureStore` (Expo) или `AsyncStorage`
3. Многоязычность: использовать `i18n-js` или `react-i18next` с теми же ключами переводов
4. Мобильное приложение работает через REST API


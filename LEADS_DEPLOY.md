# Модуль «Лиды» — установка и деплой

Короткий чек-лист для выката модуля учёта лидов на продакшн
(crm.beitfamily.co.il, cPanel, аккаунт `beitfam1`).

Пути на сервере:
- приложение: `/home/beitfam1/crm`
- Python-venv: `/home/beitfam1/virtualenv/crm/3.11/bin/python`
- backend: `/home/beitfam1/crm/backend`

---

## 1. Залить обновлённый код

Новые/изменённые файлы:
- `backend/models.py` — модели `Lead`, `LeadComment`, `Interest`; поля порогов в `Setting`; `Task.lead_id`, `Task.source_ref`.
- `backend/migrate.py` — миграции новых колонок (+ `import models` для создания новых таблиц).
- `backend/schemas.py`, `backend/routers/leads.py`, `backend/main.py` — API лидов/интересов.
- `backend/config.py` — настройки IMAP.
- `backend/import_mail_leads.py` — приём заявок с сайта из почты.
- `backend/lead_tasks.py` — генератор авто-задач (крон).
- `backend/import_1c_leads_catalog.py` — разовая миграция лидов из 1С.
- `frontend/admin.html` — вкладка «Лиды», карточка лида, пороги авто-задач в Настройках.

## 2. Миграция БД

```bash
cd /home/beitfam1/crm/backend
/home/beitfam1/virtualenv/crm/3.11/bin/python migrate.py
```

Создаёт таблицы `leads`, `lead_comments`, `interests` и добавляет
колонки: `tasks.lead_id`, `tasks.source_ref`, пороги в `settings`,
`clients.guid_1c`. Скрипт идемпотентный — повторный запуск безопасен.

## 3. Настроить `.env` (секреты)

В `/home/beitfam1/crm/backend/.env` добавить (пароль ящика — тот, что
был передан, в чат не выводим):

```
IMAP_HOST=mail.beitfamily.co.il
IMAP_PORT=993
IMAP_SSL=true
IMAP_USER=info@beitfamily.co.il
IMAP_PASS=<пароль ящика info@>
IMAP_FOLDER=INBOX
LEAD_MAIL_FROM=info@beitfamily.co.il
LEAD_MAIL_SUBJECT=Новая заявка
```

`ODATA_USER` / `ODATA_PASS` уже заданы (используются и для миграции лидов).

## 4. Перезапустить приложение

cPanel → Setup Python App → приложение `crm` → **Restart**
(или `touch /home/beitfam1/crm/passenger_wsgi.py`).

## 5. Разовая миграция лидов из 1С

Выполнить ОДИН раз (после импорта объектов — чтобы привязались к `property`):

```bash
cd /home/beitfam1/crm/backend
/home/beitfam1/virtualenv/crm/3.11/bin/python import_1c_leads_catalog.py
```

Дедуп по `Ref_Key` (`leads.guid_1c`). **На крон не ставить** — после переноса
интеграция с 1С по лидам больше не нужна.

## 6. Cron

cPanel → Cron Jobs. Логи желательно писать в `/home/beitfam1/crm/logs/`
(`mkdir -p` при необходимости).

Приём заявок с сайта — каждые 10 минут:
```
*/10 * * * * cd /home/beitfam1/crm/backend && /home/beitfam1/virtualenv/crm/3.11/bin/python import_mail_leads.py >> /home/beitfam1/crm/logs/mail_leads.log 2>&1
```

Авто-задачи (непринятые/просроченные лиды, напоминания о показах и
окончании аренды) — раз в час:
```
0 * * * * cd /home/beitfam1/crm/backend && /home/beitfam1/virtualenv/crm/3.11/bin/python lead_tasks.py >> /home/beitfam1/crm/logs/lead_tasks.log 2>&1
```

## 7. Проверка

1. Войти в админку → вкладка **Лиды**: видны счётчики (всего/новые/
   непринятые/просроченные), фильтры по статусу, источнику, квалификации,
   ответственному; поиск; карточка лида с историей общения.
2. **Настройки** → «Авто-задачи по лидам»: 4 порога редактируются и
   сохраняются (непринятый лид, ч.; просроченный, дн.; напоминание о
   показе, ч.; окончание аренды, дн.).
3. Отправить тестовую заявку на `info@` с темой «Новая заявка» →
   запустить `import_mail_leads.py` → лид появился в списке (источник «Сайт»).
4. Запустить `lead_tasks.py` → по непринятым лидам/ближайшим показам
   появились задачи (в календаре агента). Повторный запуск дублей не плодит.

---

### Пороги авто-задач (значения по умолчанию)
| Триггер | Поле | По умолчанию |
|---|---|---|
| Непринятый лид (status=new) | `lead_unaccepted_hours` | 3 ч |
| Просроченный лид (нет активности) | `lead_overdue_days` | 2 дн |
| Напоминание о показе | `showing_reminder_hours` | 2 ч |
| Окончание аренды | `lease_reminder_days` | 30 дн |

Ответственный за авто-задачу — ответственный по сущности, иначе
Администратор (Елена).

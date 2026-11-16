"""
Сброс пароля пользователя (агента/админа) Beit CRM.

Пароли хранятся как bcrypt-хэш и не восстанавливаются — этот скрипт
задаёт новый пароль для указанного email.

Запуск (из папки backend, с активированным venv):
    python reset_password.py support@digitalev.cloud НовыйПароль123

Либо задайте значения ниже и запустите без аргументов:
    python reset_password.py
"""
import sys

from database import SessionLocal
from models import Agent
from auth import hash_password

# Значения по умолчанию (используются, если не переданы аргументы командной строки)
EMAIL = "support@digitalev.cloud"
NEW_PASSWORD = "CHANGE_ME_123"


def main():
    email = sys.argv[1] if len(sys.argv) > 1 else EMAIL
    new_password = sys.argv[2] if len(sys.argv) > 2 else NEW_PASSWORD

    if new_password in ("", "CHANGE_ME_123"):
        print("⚠️  Укажите новый пароль: python reset_password.py <email> <новый_пароль>")
        return

    db = SessionLocal()
    try:
        agent = db.query(Agent).filter(Agent.email == email).first()
        if not agent:
            print(f"❌  Пользователь с email {email} не найден.")
            # Подсказка: покажем список существующих email
            emails = [a.email for a in db.query(Agent).all()]
            if emails:
                print("   Существующие аккаунты:", ", ".join(emails))
            return
        agent.hashed_password = hash_password(new_password)
        agent.is_active = True
        db.commit()
        print(f"✅  Пароль для {email} обновлён. Роль: {agent.role}. Теперь можно войти с новым паролем.")
    finally:
        db.close()


if __name__ == "__main__":
    main()

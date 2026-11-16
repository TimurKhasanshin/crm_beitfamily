"""
email_utils.py — отправка писем через SMTP (стандартная библиотека, без зависимостей).

Настройки SMTP берутся из БД (раздел «Настройки» в админке, таблица settings).
Если поле в БД пустое — используется значение из .env/config как запасной вариант.
Если SMTP-хост нигде не задан, письмо не отправляется, а его содержимое
(в частности ссылка сброса пароля) выводится в лог — удобно для локальной разработки.
"""
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr

from sqlalchemy.orm import Session

from app_settings import get_settings
from config import settings as env_settings

logger = logging.getLogger("beit.email")


@dataclass
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    sender: str
    sender_name: str
    use_tls: bool
    use_ssl: bool

    @property
    def configured(self) -> bool:
        return bool(self.host and self.sender)


def resolve_smtp(db: Session) -> SmtpConfig:
    """Собирает SMTP-конфигурацию: значения из БД, для пустых полей — из .env/config."""
    s = get_settings(db)
    return SmtpConfig(
        host=(s.smtp_host or env_settings.smtp_host or "").strip(),
        port=s.smtp_port or env_settings.smtp_port or 587,
        user=(s.smtp_user or env_settings.smtp_user or "").strip(),
        password=s.smtp_password or env_settings.smtp_password or "",
        sender=(s.smtp_from or env_settings.smtp_from or "").strip(),
        sender_name=(s.smtp_from_name or env_settings.smtp_from_name or "Beit CRM").strip(),
        use_tls=bool(s.smtp_use_tls),
        use_ssl=bool(s.smtp_use_ssl),
    )


def send_email(cfg: SmtpConfig, to: str, subject: str,
               text_body: str, html_body: str | None = None) -> tuple[bool, str | None]:
    """
    Отправляет письмо, используя переданную конфигурацию SMTP.
    Возвращает (True, None) при успехе или (False, "причина") при ошибке /
    если SMTP не настроен (тогда содержимое пишется в лог).
    """
    if not cfg.configured:
        logger.warning(
            "SMTP не настроен — письмо не отправлено. Кому: %s | Тема: %s\n%s",
            to, subject, text_body,
        )
        return False, "SMTP is not configured"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((cfg.sender_name, cfg.sender))
    msg["To"] = to
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    try:
        if cfg.use_ssl:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(cfg.host, cfg.port, context=context, timeout=15) as server:
                if cfg.user:
                    server.login(cfg.user, cfg.password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg.host, cfg.port, timeout=15) as server:
                if cfg.use_tls:
                    server.starttls(context=ssl.create_default_context())
                if cfg.user:
                    server.login(cfg.user, cfg.password)
                server.send_message(msg)
        logger.info("Письмо отправлено: %s | %s", to, subject)
        return True, None
    except Exception as exc:  # noqa: BLE001
        logger.error("Ошибка отправки письма на %s: %s", to, exc)
        return False, str(exc)


# ── Тексты письма восстановления пароля по языкам ─────────────────────────────
_RESET_I18N = {
    "ru": {
        "dir": "ltr",
        "subject": "Восстановление пароля · Beit CRM",
        "greeting": lambda name: f"Здравствуйте, {name}!",
        "intro": "Вы запросили восстановление пароля в Beit CRM.",
        "cta_line": "Нажмите кнопку, чтобы задать новый пароль:",
        "button": "Сбросить пароль",
        "or_copy": "Или скопируйте ссылку:",
        "expiry": lambda m: f"Ссылка действует {m} минут. Если вы не запрашивали сброс — просто проигнорируйте это письмо.",
    },
    "en": {
        "dir": "ltr",
        "subject": "Password reset · Beit CRM",
        "greeting": lambda name: f"Hello, {name}!",
        "intro": "You requested a password reset in Beit CRM.",
        "cta_line": "Click the button to set a new password:",
        "button": "Reset password",
        "or_copy": "Or copy the link:",
        "expiry": lambda m: f"The link is valid for {m} minutes. If you didn't request a reset, just ignore this email.",
    },
    "he": {
        "dir": "rtl",
        "subject": "שחזור סיסמה · Beit CRM",
        "greeting": lambda name: f"שלום, {name}!",
        "intro": "ביקשת לשחזר סיסמה ב-Beit CRM.",
        "cta_line": "לחץ על הכפתור כדי להגדיר סיסמה חדשה:",
        "button": "איפוס סיסמה",
        "or_copy": "או העתק את הקישור:",
        "expiry": lambda m: f"הקישור בתוקף למשך {m} דקות. אם לא ביקשת איפוס — התעלם מהודעה זו.",
    },
}


def send_password_reset_email(cfg: SmtpConfig, to: str, name: str,
                              reset_url: str, lang: str = "ru") -> bool:
    """Отправляет письмо со ссылкой восстановления пароля на языке пользователя."""
    minutes = env_settings.reset_token_expire_minutes
    tr = _RESET_I18N.get((lang or "ru").lower(), _RESET_I18N["ru"])
    align = "right" if tr["dir"] == "rtl" else "left"

    text_body = (
        f"{tr['greeting'](name)}\n\n"
        f"{tr['intro']}\n"
        f"{tr['cta_line']}\n\n{reset_url}\n\n"
        f"{tr['expiry'](minutes)}\n\n"
        f"— Beit CRM"
    )
    html_body = f"""\
<div dir="{tr['dir']}" style="font-family:Arial,Helvetica,sans-serif;max-width:480px;margin:0 auto;padding:24px;color:#1a2233;text-align:{align}">
  <h2 style="color:#8E040D;margin:0 0 4px">Beit CRM</h2>
  <p>{tr['greeting'](f'<b>{name}</b>')}</p>
  <p>{tr['intro']}<br>{tr['cta_line']}</p>
  <p style="text-align:center;margin:28px 0">
    <a href="{reset_url}" style="background:#E30613;color:#fff;text-decoration:none;
       padding:12px 28px;border-radius:8px;font-weight:600;display:inline-block">
       {tr['button']}
    </a>
  </p>
  <p style="font-size:13px;color:#667">{tr['or_copy']}<br>
     <a href="{reset_url}" style="color:#0a58ca;word-break:break-all">{reset_url}</a></p>
  <p style="font-size:13px;color:#889">{tr['expiry'](minutes)}</p>
</div>"""
    ok, _ = send_email(cfg, to, tr["subject"], text_body, html_body)
    return ok

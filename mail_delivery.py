"""Transporte opcional para códigos; não envia dados do projeto."""
from email.message import EmailMessage
import os
from smtplib import SMTPException, SMTP_SSL
import ssl

from auth import email_key
from review import MailUnavailable


def smtp_sender(settings=None):
    settings = os.environ if settings is None else settings
    host = settings.get("EC_SMTP_HOST", "").strip()
    sender = email_key(settings.get("EC_SMTP_FROM", ""))
    user = settings.get("EC_SMTP_USER", "")
    password = settings.get("EC_SMTP_PASSWORD", "")
    try:
        port = int(settings.get("EC_SMTP_PORT", "465"))
    except ValueError:
        port = 0
    if not host or not sender or not 1 <= port <= 65535 or bool(user) != bool(password):
        raise ValueError("Confira EC_SMTP_HOST, EC_SMTP_FROM, porta e credenciais SMTP.")
    context = ssl.create_default_context()

    def send(recipient, code):
        message = EmailMessage()
        message["From"] = sender
        message["To"] = recipient
        message["Subject"] = "Entrega Clara: código de verificação"
        message.set_content(f"Seu código é {code}. Digite-o no navegador que fez a solicitação. "
                            "Se você não pediu este código, ignore esta mensagem.")
        try:
            with SMTP_SSL(host, port, context=context, timeout=5) as client:
                if user:
                    client.login(user, password)
                refused = client.send_message(message, from_addr=sender, to_addrs=[recipient])
                if refused:
                    raise MailUnavailable()
        except (OSError, SMTPException) as error:
            raise MailUnavailable() from error
    return send

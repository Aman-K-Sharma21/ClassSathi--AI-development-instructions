from dataclasses import dataclass, field
from email.message import EmailMessage as StdlibEmailMessage
import os
from pathlib import Path
import smtplib
import ssl
from typing import Protocol
from uuid import uuid4

from app.config import Settings


class EmailDeliveryError(Exception):
    """Raised when an email cannot be delivered by the configured backend."""


@dataclass(frozen=True)
class EmailMessage:
    recipient: str = field(repr=False)
    subject: str
    body: str = field(repr=False)


class EmailProvider(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class UnconfiguredEmailProvider:
    def send(self, message: EmailMessage) -> None:
        del message
        raise EmailDeliveryError


class FileEmailProvider:
    """Development/test outbox that writes messages to a private local folder."""

    def __init__(self, settings: Settings) -> None:
        self.outbox = settings.email_outbox_dir.resolve()

    def send(self, message: EmailMessage) -> None:
        temporary_path: Path | None = None
        try:
            self.outbox.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.outbox.chmod(0o700)
            content = (
                f"To: {message.recipient}\n"
                f"Subject: {message.subject}\n"
                "\n"
                f"{message.body}\n"
            )
            temporary_path = self.outbox / f".{uuid4().hex}.tmp"
            final_path = self.outbox / f"{uuid4().hex}.eml"
            descriptor = os.open(
                temporary_path,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary_path, final_path)
        except OSError:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise EmailDeliveryError from None


class SmtpEmailProvider:
    """Provider-neutral SMTP delivery using the standard library."""

    def __init__(self, settings: Settings) -> None:
        self.host = settings.email_smtp_host or ""
        self.port = settings.email_smtp_port
        self.username = settings.email_smtp_username
        self.password = (
            settings.email_smtp_password.get_secret_value()
            if settings.email_smtp_password is not None
            else ""
        )
        self.starttls = settings.email_smtp_starttls
        self.timeout = settings.email_smtp_timeout_seconds
        self.from_address = settings.email_from_address

    def send(self, message: EmailMessage) -> None:
        outgoing = StdlibEmailMessage()
        outgoing["From"] = self.from_address
        outgoing["To"] = message.recipient
        outgoing["Subject"] = message.subject
        outgoing.set_content(message.body)
        try:
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as client:
                if self.starttls:
                    client.starttls(context=ssl.create_default_context())
                if self.username:
                    client.login(self.username, self.password)
                client.send_message(outgoing)
        except (OSError, smtplib.SMTPException):
            raise EmailDeliveryError from None


def get_email_provider(settings: Settings) -> EmailProvider | None:
    if settings.email_backend == "unconfigured":
        return None
    if settings.email_backend == "file":
        return FileEmailProvider(settings)
    return SmtpEmailProvider(settings)

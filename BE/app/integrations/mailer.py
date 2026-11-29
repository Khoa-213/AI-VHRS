"""Email port. ConsoleMailer is the dev/test adapter; SmtpMailer sends for real when SMTP_HOST is configured.

SmtpMailer sends the text as text/plain plus an HTML alternative with the AI-VHRS logo inline (`mail_html`), and a
`Reply-To` when SMTP_REPLY_TO is set (the From must be on the verified sending domain; replies go to the project mailbox).

A message may carry files (`Attachment`, owner request 2026-11-29: the quotation PDF goes with the "quotation ready" e-mail).
`attachments` is only passed when there is one, so a mailer that knows nothing about files keeps working for every other mail."""
import logging
import smtplib
from collections.abc import Sequence
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Protocol

from app.core.config import get_settings
from app.integrations import mail_html

log = logging.getLogger("app.mail")


@dataclass(frozen=True)
class Attachment:
    filename: str
    data: bytes
    mime: str = "application/pdf"


class Mailer(Protocol):
    def send(self, to: str, subject: str, body: str, attachments: Sequence[Attachment] = ()) -> None: ...


class ConsoleMailer:
    """Logs the message and keeps it in `outbox` so tests can read it; the files of a message are kept in `attached`."""

    outbox: list[tuple[str, str, str]] = []
    attached: list[tuple[str, str, list[Attachment]]] = []

    def send(self, to: str, subject: str, body: str, attachments: Sequence[Attachment] = ()) -> None:
        self.outbox.append((to, subject, body))
        if attachments:
            self.attached.append((to, subject, list(attachments)))
        log.info("MAIL to=%s subject=%s attachments=%s", to, subject, [a.filename for a in attachments])


class SmtpMailer:
    """Plain SMTP with STARTTLS. Failures are raised to the caller, which decides whether they matter (alerts only log them)."""

    def __init__(self, host: str, port: int, user: str | None, password: str | None, sender: str, starttls: bool = True,
                 timeout: float = 10.0, factory=smtplib.SMTP, reply_to: str | None = None, html: bool = True):
        self.host, self.port, self.user, self.password = host, port, user, password
        self.sender, self.starttls, self.timeout, self.factory = sender, starttls, timeout, factory
        self.reply_to, self.html = (reply_to or "").strip() or None, html

    def build(self, to: str, subject: str, body: str, attachments: Sequence[Attachment] = ()) -> EmailMessage:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"], msg["Date"] = self.sender, to, subject, formatdate(localtime=False)
        domain = self.sender.rsplit("@", 1)[-1].strip(" >") if "@" in self.sender else None
        msg["Message-ID"] = make_msgid(domain=domain or None)
        if self.reply_to:
            msg["Reply-To"] = self.reply_to
        msg.set_content(body)
        if self.html:
            images = mail_html.inline_images()
            msg.add_alternative(mail_html.render(body, subject, with_logo=bool(images), with_dark_logo=len(images) > 1),
                                subtype="html")
            for cid, png in images:              # multipart/alternative > multipart/related(html, logos)
                msg.get_payload()[1].add_related(png, "image", "png", cid=f"<{cid}>", filename=f"{cid}.png",
                                                 disposition="inline")
        for a in attachments:                    # multipart/mixed > (the text and HTML above), the files
            maintype, _, subtype = a.mime.partition("/")
            msg.add_attachment(a.data, maintype=maintype or "application", subtype=subtype or "octet-stream",
                               filename=a.filename)
        return msg

    def send(self, to: str, subject: str, body: str, attachments: Sequence[Attachment] = ()) -> None:
        msg = self.build(to, subject, body, attachments)
        with self.factory(self.host, self.port, timeout=self.timeout) as smtp:
            if self.starttls:
                smtp.starttls()
            if self.user and self.password:
                smtp.login(self.user, self.password)
            smtp.send_message(msg)
        log.info("MAIL sent to=%s subject=%s attachments=%s", to, subject, [a.filename for a in attachments])


_mailer: Mailer = ConsoleMailer()


def get_mailer() -> Mailer:
    s = get_settings()
    if s.smtp_host and (s.smtp_from or s.smtp_user):
        return SmtpMailer(s.smtp_host, s.smtp_port, s.smtp_user, s.smtp_password, s.smtp_from or s.smtp_user or "",
                          s.smtp_starttls, s.smtp_timeout_seconds, reply_to=s.smtp_reply_to, html=s.smtp_html)
    return _mailer

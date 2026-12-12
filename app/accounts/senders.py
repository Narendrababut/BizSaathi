"""Send one-time codes by SMS (MSG91) or email (SMTP). Without credentials both are dry-run: the code is logged
(staging only), so testers can read it from the app's logs. Tests replace these with fakes."""

import logging
import smtplib
from email.message import EmailMessage

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)


def _mask(target: str) -> str:
    if "@" in target:
        name, _, domain = target.partition("@")
        return f"{name[:2]}***@{domain}"
    return f"{target[:4]}******{target[-2:]}"


class SmsSender:
    def send_code(self, mobile: str, code: str) -> None:
        s = get_settings()
        if not s.msg91_authkey or not s.msg91_otp_template_id:
            log.info("SMS dry-run to %s: login code %s", _mask(mobile), code)
            return
        # MSG91 Flow API: the DLT-approved template holds the text; we send only the variable.
        r = httpx.post("https://control.msg91.com/api/v5/flow", timeout=15,
                       headers={"authkey": s.msg91_authkey, "content-type": "application/json"},
                       json={"template_id": s.msg91_otp_template_id, "short_url": "0",
                             "recipients": [{"mobiles": mobile, "otp": code}]})
        if r.status_code >= 400:
            log.warning("SMS to %s failed: HTTP %s", _mask(mobile), r.status_code)


class EmailSender:
    def send(self, to: str, subject: str, body: str, code: str | None = None) -> None:
        s = get_settings()
        if not s.smtp_host:
            log.info("Email dry-run to %s: %s%s", _mask(to), subject, f" (code {code})" if code else "")
            return
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.mail_from, to, subject
        msg.set_content(body)
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
                smtp.starttls()
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password)
                smtp.send_message(msg)
        except (OSError, smtplib.SMTPException) as e:
            log.warning("Email to %s failed: %s", _mask(to), type(e).__name__)


def get_sms() -> SmsSender:
    return SmsSender()


def get_mailer() -> EmailSender:
    return EmailSender()

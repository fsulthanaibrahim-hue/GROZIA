"""Outgoing email over SMTP. The one place GROZIA sends mail from.

Settings come only from the backend environment (services/api/.env or the container's environment), never from the
browser, and the password is never logged or returned by the API:

  SMTP_HOST         mail server, e.g. smtp.gmail.com                      (required to send)
  SMTP_PORT         587 for STARTTLS, 465 for SSL, 25 / 1025 for a plain local server   (default 587, or 465 with SSL)
  SMTP_USERNAME     login (often the full address); leave empty for a server without login
  SMTP_PASSWORD     password or app password
  SMTP_FROM_EMAIL   the sender address customers see                       (required to send)
  SMTP_FROM_NAME    the sender name customers see                          (default: GROZIA)
  SMTP_USE_TLS      true: upgrade the connection with STARTTLS             (default true)
  SMTP_USE_SSL      true: connect over SSL from the start (port 465)       (default false)
  SMTP_TIMEOUT      seconds to wait for the server                         (default 15)

"Sent" means the SMTP server accepted the message for delivery (it answered 250 to the message and refused no
recipient). Whether it then reaches the inbox is up to the receiving mail system.
"""
import os
import re
import smtplib
import socket
import ssl
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid


class EmailError(Exception):
    """Sending failed; the message says why in words staff can act on (never includes the password).
    kind: the stage that failed: config, connection, tls, auth or delivery."""

    def __init__(self, message: str, kind: str = "delivery"):
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    username: str
    password: str
    from_email: str
    from_name: str
    use_tls: bool
    use_ssl: bool
    timeout: float


def _flag(name: str, default: bool) -> bool:
    v = os.getenv(name, "").strip().lower()
    return default if not v else v in ("1", "true", "yes", "on")


def smtp_config() -> SmtpConfig:
    use_ssl = _flag("SMTP_USE_SSL", False)
    port = os.getenv("SMTP_PORT", "").strip()
    try:
        timeout = float(os.getenv("SMTP_TIMEOUT", "") or 15)
    except ValueError:
        timeout = 15.0
    return SmtpConfig(
        host=os.getenv("SMTP_HOST", "").strip(),
        port=int(port) if port.isdigit() else (465 if use_ssl else 587),
        username=os.getenv("SMTP_USERNAME", "").strip(),
        password=os.getenv("SMTP_PASSWORD", ""),
        from_email=os.getenv("SMTP_FROM_EMAIL", "").strip(),
        from_name=os.getenv("SMTP_FROM_NAME", "").strip() or "GROZIA",
        use_tls=_flag("SMTP_USE_TLS", True) and not use_ssl,  # SSL already encrypts; STARTTLS would be a second layer
        use_ssl=use_ssl,
        timeout=timeout,
    )


def missing_settings(cfg: SmtpConfig | None = None) -> list[str]:
    cfg = cfg or smtp_config()
    return [n for n, v in (("SMTP_HOST", cfg.host), ("SMTP_FROM_EMAIL", cfg.from_email)) if not v]


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def config_problems(cfg: SmtpConfig | None = None) -> list[str]:
    """Everything wrong with the settings that can be seen without connecting (no secrets in the text)."""
    cfg = cfg or smtp_config()
    out = [f"{n} is missing in the API environment." for n in missing_settings(cfg)]
    raw_port = os.getenv("SMTP_PORT", "").strip()
    if raw_port and not (raw_port.isdigit() and 1 <= int(raw_port) <= 65535):
        out.append(f"SMTP_PORT must be a number from 1 to 65535 (it is '{raw_port[:10]}').")
    if cfg.from_email and not EMAIL_RE.match(cfg.from_email):
        out.append("SMTP_FROM_EMAIL is not a valid email address.")
    if _flag("SMTP_USE_SSL", False) and _flag("SMTP_USE_TLS", False) and os.getenv("SMTP_USE_TLS", "").strip():
        out.append("SMTP_USE_SSL and SMTP_USE_TLS are both true: use SSL (port 465) or STARTTLS (port 587), not both.")
    if cfg.username and not cfg.password:
        out.append("SMTP_USERNAME is set but SMTP_PASSWORD is empty.")
    if cfg.password and not cfg.username:
        out.append("SMTP_PASSWORD is set but SMTP_USERNAME is empty.")
    if cfg.host.lower() == "smtp.gmail.com" and cfg.username and cfg.from_email and cfg.from_email.lower() != cfg.username.lower():
        out.append(f"Gmail sends only as the signed-in account: SMTP_FROM_EMAIL should be {cfg.username} (or an alias "
                   "verified in Gmail), otherwise Gmail replaces the sender.")
    if cfg.use_ssl and cfg.port == 587:
        out.append("Port 587 uses STARTTLS: set SMTP_USE_SSL=false and SMTP_USE_TLS=true (or use port 465 for SSL).")
    if not cfg.use_ssl and cfg.port == 465:
        out.append("Port 465 uses SSL: set SMTP_USE_SSL=true (or use port 587 with SMTP_USE_TLS=true).")
    return out


def is_configured() -> bool:
    return not missing_settings()


def _security(cfg: SmtpConfig) -> str:
    return "SSL" if cfg.use_ssl else "STARTTLS" if cfg.use_tls else "none (plain connection)"


def public_status() -> dict:
    """What staff screens may know about the mail setup. Never the password; the login name only for the Owner screen."""
    cfg = smtp_config()
    missing = missing_settings(cfg)
    return {"configured": not missing, "missing": missing, "from": cfg.from_email or None}


def admin_status() -> dict:
    """The Owner's view of the settings (Settings > Email). The password is reported only as set / not set."""
    cfg = smtp_config()
    return {**public_status(), "host": cfg.host or None, "port": cfg.port, "security": _security(cfg),
            "username": cfg.username or None, "password_set": bool(cfg.password), "from_name": cfg.from_name,
            "timeout": cfg.timeout, "problems": config_problems(cfg)}


@contextmanager
def _smtp(cfg: SmtpConfig, to: str | None = None, steps: list | None = None):
    """An open, encrypted (as configured) and logged-in connection. Errors become EmailError in plain words, with the
    stage that failed as its kind. `steps` (optional) collects what succeeded, for the connection check."""
    where = f"{cfg.host}:{cfg.port}"
    note = (lambda name, detail: steps.append({"step": name, "ok": True, "detail": detail})) if steps is not None else (lambda *_: None)
    stage = "connection"
    try:
        if cfg.use_ssl:
            stage = "tls"  # SSL is negotiated while connecting
            server: smtplib.SMTP = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=cfg.timeout, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(cfg.host, cfg.port, timeout=cfg.timeout)
        with server:
            code, _ = server.ehlo()
            note("Connect", f"Connected to {where}" + (" over SSL" if cfg.use_ssl else "") + f" (server answered {code}).")
            stage = "tls"
            if cfg.use_tls:
                if not server.has_extn("starttls"):
                    raise EmailError(f"The mail server {where} does not offer STARTTLS. Set SMTP_USE_TLS=false only for a "
                                     "trusted local server, or use SMTP_USE_SSL=true with port 465.", "tls")
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
                note("Encryption", "STARTTLS: the connection is encrypted and the certificate is valid.")
            elif cfg.use_ssl:
                note("Encryption", "SSL: the connection is encrypted and the certificate is valid.")
            else:
                note("Encryption", "None: the connection is not encrypted (only for a trusted local server).")
            stage = "auth"
            if cfg.username:
                server.login(cfg.username, cfg.password)
                note("Login", "The server accepted the SMTP login.")
            else:
                note("Login", "No login configured (SMTP_USERNAME is empty); the server did not ask for one here.")
            stage = "delivery"
            yield server
    except EmailError:
        raise
    except smtplib.SMTPAuthenticationError as e:
        raise EmailError(f"The mail server {where} rejected the SMTP login (check SMTP_USERNAME / SMTP_PASSWORD; "
                         f"Gmail needs an app password): {_reply(e)}", "auth") from None
    except smtplib.SMTPRecipientsRefused as e:
        raise EmailError(f"The mail server refused the address {to}: {_reply(next(iter(e.recipients.values())))}", "delivery") from None
    except smtplib.SMTPSenderRefused as e:
        raise EmailError(f"The mail server refused the sender {cfg.from_email} (check SMTP_FROM_EMAIL): {_reply(e)}", "delivery") from None
    except smtplib.SMTPNotSupportedError as e:
        raise EmailError(f"The mail server {where} does not support this: {e}", stage) from None
    except smtplib.SMTPException as e:
        if stage == "auth":  # Gmail, for one, just drops the connection on a wrong app password
            raise EmailError(f"The mail server {where} ended the connection during the SMTP login: usually a wrong "
                             f"SMTP_USERNAME / SMTP_PASSWORD (Gmail needs a 16-letter app password) ({_reply(e)})", "auth") from None
        raise EmailError(f"The mail server {where} did not accept the request: {_reply(e)}", stage) from None
    except ssl.SSLError as e:
        raise EmailError(f"Secure connection to {where} failed ({e.reason or e}). Port 465 needs SMTP_USE_SSL=true; "
                         "port 587 needs SMTP_USE_TLS=true.", "tls") from None
    except (socket.timeout, TimeoutError):
        raise EmailError(f"The mail server {where} did not answer within {cfg.timeout:g} seconds.",
                         "connection" if stage == "connection" else stage) from None
    except socket.gaierror:
        raise EmailError(f"The mail server name {cfg.host} could not be found (check SMTP_HOST).", "connection") from None
    except OSError as e:
        raise EmailError(f"Could not connect to the mail server {where}: {e.strerror or e}.", stage) from None


# What each outcome is called on the Settings > Email screen.
STATUS = {"not_configured": "Not Configured", "complete": "Configuration Complete", "connection": "Connection Failed",
          "tls": "TLS Failed", "auth": "Authentication Failed", "verified": "Connection Verified",
          "sent": "Test Email Sent", "delivery": "Delivery Failed", "config": "Not Configured"}


def check_connection() -> dict:
    """Connect, encrypt and log in as configured, then check the sender with MAIL FROM and reset: nothing is sent.
    Returns {"ok", "result", "label", "steps": [{step, ok, detail}], "error"} for the Owner's Settings screen."""
    cfg = smtp_config()
    steps: list[dict] = []
    problems = config_problems(cfg)
    if problems:
        return {"ok": False, "result": "not_configured", "label": STATUS["not_configured"],
                "steps": [{"step": "Settings", "ok": False, "detail": " ".join(problems)}], "error": problems[0]}
    steps.append({"step": "Settings", "ok": True, "detail": f"Host, port, sender and {_security(cfg)} settings are complete."})
    try:
        with _smtp(cfg, steps=steps) as server:
            code, reply = server.mail(cfg.from_email)
            if code != 250:
                raise EmailError(f"The mail server refused the sender {cfg.from_email}: {_reply((code, reply))}", "delivery")
            server.rset()
            steps.append({"step": "Sender", "ok": True, "detail": f"The server accepts mail from {cfg.from_email} (nothing was sent)."})
    except EmailError as e:
        name = {"connection": "Connect", "tls": "Encryption", "auth": "Login"}.get(e.kind, "Sender")
        steps.append({"step": name, "ok": False, "detail": str(e)})
        return {"ok": False, "result": e.kind, "label": STATUS.get(e.kind, "Connection Failed"), "steps": steps, "error": str(e)}
    return {"ok": True, "result": "verified", "label": STATUS["verified"], "steps": steps, "error": None}


def send_email(to: str, subject: str, html: str, text: str) -> str:
    """Send one message; returns its Message-ID once the server has accepted it. Raises EmailError otherwise."""
    cfg = smtp_config()
    missing = missing_settings(cfg)
    if missing:
        raise EmailError(f"Email is not set up on the server: {', '.join(missing)} missing in the API environment.", "config")
    domain = cfg.from_email.rsplit("@", 1)[-1] or "grozia.local"
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((cfg.from_name, cfg.from_email))
    msg["To"] = to
    msg["Message-ID"] = make_msgid(domain=domain)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    with _smtp(cfg, to) as server:
        try:
            refused = server.send_message(msg)
        except smtplib.SMTPRecipientsRefused as e:
            raise EmailError(f"The mail server refused the address {to}: {_reply(next(iter(e.recipients.values())))}", "delivery") from None
        except smtplib.SMTPSenderRefused as e:
            raise EmailError(f"The mail server refused the sender {cfg.from_email} (check SMTP_FROM_EMAIL): {_reply(e)}", "delivery") from None
        except smtplib.SMTPException as e:
            raise EmailError(f"The mail server {cfg.host}:{cfg.port} did not accept the message: {_reply(e)}", "delivery") from None
    if refused:
        raise EmailError(f"The mail server refused the recipient {to}: {_reply(next(iter(refused.values())))}", "delivery")
    return msg["Message-ID"]


def startup_summary() -> str:
    """One line for the API log at startup: whether email is set up and how (never the password)."""
    cfg = smtp_config()
    problems = config_problems(cfg)
    if missing_settings(cfg):
        return "GROZIA email: not set up (" + ", ".join(missing_settings(cfg)) + " missing in services/api/.env); customer emails will be recorded as Failed."
    head = f"GROZIA email: {cfg.host}:{cfg.port} ({_security(cfg)}), from {cfg.from_email}, login {'set' if cfg.username else 'none'}"
    return head + (f". Check the settings: {' '.join(problems)}" if problems else ".")


def _reply(e) -> str:
    """An SMTP reply (code, bytes) or exception as short text."""
    code, raw = (getattr(e, "smtp_code", None), getattr(e, "smtp_error", None)) if isinstance(e, Exception) else (e[0], e[1])
    if raw is None:
        return str(e)[:200]
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    return f"{code} {' '.join(text.split())}"[:200]

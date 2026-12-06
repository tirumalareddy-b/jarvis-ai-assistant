"""Email: send through Gmail (free, needs an App Password in .env) or open a ready Gmail draft."""
import json
import re
import smtplib
import ssl
import webbrowser
from email.message import EmailMessage
from urllib.parse import quote

from config import settings
from core.logger import get_logger
from tools.registry import Param, ToolError, is_windows, tool

log = get_logger("jarvis.tools.email")

EMAIL_RE = re.compile(r"^[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+$")
CONTACTS_FILE = settings.DATA_DIR / "contacts.json"


def _load_contacts() -> dict[str, str]:
    try:
        data = json.loads(CONTACTS_FILE.read_text(encoding="utf-8"))
        return {str(k).lower(): str(v) for k, v in data.items()}
    except (OSError, json.JSONDecodeError):
        return {}


def resolve_recipient(to: str) -> str:
    """Accept an email address or a saved contact name. Exactly one recipient."""
    text = to.strip(" ,.;<>")
    if EMAIL_RE.match(text):
        return text
    if re.search(r"\b(?:profile|account)$", text, re.I) and is_windows():      # "personal thirumala profile"
        from tools.browser_tools import chrome_profiles, find_chrome_profile
        folder = find_chrome_profile(text)
        address = chrome_profiles()[folder]["email"]
        if address:
            return address
        raise ToolError(f"The Chrome profile '{text}' has no Google email address.")
    contacts = _load_contacts()
    key = text.lower()
    if key in contacts:
        return contacts[key]
    partial = {v for k, v in contacts.items() if key and key in k}
    if len(partial) == 1:
        return partial.pop()
    raise ToolError(f"I don't know who '{to}' is. Give me their email address, or teach me: "
                    f"'save contact {to} as name@gmail.com'.")


def _one_line(text: str) -> str:
    return " ".join(text.split())        # newlines in a subject could inject extra mail headers


def smtp_ready() -> bool:
    return bool(settings.SMTP_USER and settings.SMTP_APP_PASSWORD)


def _compose_url(address: str, subject: str, body: str, sender: str = "") -> str:
    url = (f"https://mail.google.com/mail/?view=cm&fs=1&to={quote(address)}"
           f"&su={quote(subject)}&body={quote(body[:1500])}")
    account = sender or settings.SMTP_USER
    if account:
        url += f"&authuser={quote(account)}"
    return url


def _open_draft(url: str, profile: str = "") -> None:
    if profile:                                         # the draft opens inside that Chrome profile
        from tools.browser_tools import open_in_chrome_profile
        open_in_chrome_profile(profile=profile, url=url)
        return
    if is_windows() and settings.CHROME_ACCOUNT:
        from tools.browser_tools import open_in_chrome_profile
        try:
            open_in_chrome_profile(profile=settings.CHROME_ACCOUNT, url=url)
            return
        except ToolError:
            log.warning("Chrome profile not found, using the default browser for the draft")
    webbrowser.open(url)


@tool("compose_email", "Open a ready-written Gmail draft (to, subject, body) so the user can press Send.",
      {"to": Param(str, True, "email address or saved contact name"),
       "body": Param(str, False, "message text"),
       "subject": Param(str, False, "subject line"),
       "profile": Param(str, False, "Chrome profile (name or email) to write the mail from")})
def compose_email(to: str, body: str = "", subject: str = "", profile: str = "") -> str:
    address = resolve_recipient(to)
    subject = _one_line(subject) or f"Message from {settings.USER_NAME}"
    sender = ""
    if profile.strip():
        from tools.browser_tools import chrome_profiles, find_chrome_profile
        require = is_windows()
        if not require:
            raise ToolError("Opening a Chrome profile only works on Windows.")
        sender = chrome_profiles()[find_chrome_profile(profile.strip())]["email"]
    _open_draft(_compose_url(address, subject, body, sender), profile.strip())
    log.info("Opened Gmail draft for %s (profile %s)", address, profile or "-")
    where = f" from the '{profile}' profile" if profile.strip() else ""
    return f"Opened a Gmail draft to {address}{where}. Check it and press Send."


@tool("send_email", "Send an email through Gmail right now (to, subject, body).",
      {"to": Param(str, True, "email address or saved contact name"),
       "body": Param(str, True, "message text"),
       "subject": Param(str, False, "subject line")}, risk="confirm")
def send_email(to: str, body: str, subject: str = "") -> str:
    address = resolve_recipient(to)
    subject = _one_line(subject) or f"Message from {settings.USER_NAME}"
    if not smtp_ready():
        _open_draft(_compose_url(address, subject, body))
        return (f"Gmail sending is not set up yet, so I opened a draft to {address}. "
                "Press Send. (To send automatically, add JARVIS_SMTP_APP_PASSWORD in .env.)")
    msg = EmailMessage()
    msg["From"] = settings.SMTP_USER
    msg["To"] = address
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=25,
                              context=ssl.create_default_context()) as server:
            server.login(settings.SMTP_USER, settings.SMTP_APP_PASSWORD)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise ToolError("Gmail refused the login. Use a Google App Password (needs 2-Step "
                        "Verification) in JARVIS_SMTP_APP_PASSWORD, not your normal password.") from None
    except smtplib.SMTPRecipientsRefused:
        raise ToolError(f"Gmail says {address} is not a valid recipient.") from None
    except (smtplib.SMTPException, OSError) as exc:
        raise ToolError(f"Could not send the email ({exc.__class__.__name__}). "
                        "Check your internet connection.") from None
    log.info("Email sent to %s", address)
    return f"Email sent to {address}."


@tool("save_contact", "Remember a contact's name and email address for later emails.",
      {"name": Param(str, True, "contact name"), "email": Param(str, True, "email address")},
      risk="confirm")
def save_contact(name: str, email: str) -> str:
    email = email.strip()
    if not EMAIL_RE.match(email):
        raise ToolError(f"'{email}' is not a valid email address.")
    contacts = _load_contacts()
    contacts[name.strip().lower()] = email
    CONTACTS_FILE.write_text(json.dumps(contacts, indent=2), encoding="utf-8")
    log.info("Saved contact %s", name)
    return f"Saved {name} as {email}."

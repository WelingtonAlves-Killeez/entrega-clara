"""Contas e sessões locais do freelancer."""
import hashlib
import hmac
from http.cookies import CookieError, SimpleCookie
import re
import secrets

SESSION = "ec_session"
PREAUTH = "ec_form"
REVIEW = "ec_review_browser"
LEGACY = "ec_workspace"
THEME = "ec_theme"
SESSION_AGE = 7 * 86400
FORM_AGE = 3600
LOGIN_WINDOW = 15 * 60
LOGIN_LIMIT = 8
HASH_ROUNDS = 600_000
TOKEN_PATTERN = re.compile(r"[a-f0-9]{64}")
EMAIL_PATTERN = re.compile(r"[a-z0-9.!#$%&'*+/=?^_{|}~-]+@[a-z0-9-]+(?:[.][a-z0-9-]+)+", re.ASCII)

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, salt TEXT NOT NULL,
    password_hash TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    credential_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id),
    expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
    email TEXT NOT NULL, attempted INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS recent_login_attempts ON login_attempts(email, attempted);
CREATE INDEX IF NOT EXISTS login_attempt_expiry ON login_attempts(attempted);
"""


def token():
    return secrets.token_hex(32)


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def read_cookies(header):
    try:
        jar = SimpleCookie(header)
    except CookieError:
        return {}
    cookies = {name: jar[name].value for name in (SESSION, PREAUTH, REVIEW, LEGACY)
               if name in jar and TOKEN_PATTERN.fullmatch(jar[name].value)}
    if THEME in jar and jar[THEME].value in {"light", "dark", "system"}:
        cookies[THEME] = jar[THEME].value
    return cookies


def cookie(name, value="", age=0, *, secure=False):
    flags = "; Secure" if secure else ""
    return "Set-Cookie", f"{name}={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}{flags}"


def email_key(value):
    email = value.strip().lower()
    return email if len(email) <= 254 and EMAIL_PATTERN.fullmatch(email) else ""


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), HASH_ROUNDS
    ).hex()


def create_account(db, email, password, now):
    account_id = "account:" + secrets.token_hex(16)
    salt = secrets.token_hex(16)
    inserted = db.execute(
        "INSERT INTO accounts VALUES (?, ?, ?, ?, ?) ON CONFLICT(email) DO NOTHING",
        (account_id, email, salt, password_hash(password, salt), now),
    )
    return account_id if inserted.rowcount else None


def check_login(db, email, password, now):
    db.execute("DELETE FROM login_attempts WHERE attempted <= ?", (now - LOGIN_WINDOW,))
    count = db.execute("SELECT COUNT(*) FROM login_attempts WHERE email = ?", (email,)).fetchone()[0]
    if count >= LOGIN_LIMIT:
        return "limited", None
    account = db.execute("SELECT * FROM accounts WHERE email = ?", (email,)).fetchone()
    salt = account["salt"] if account else "00" * 16
    expected = account["password_hash"] if account else "00" * 32
    valid = hmac.compare_digest(password_hash(password, salt), expected)
    if account and valid:
        db.execute("DELETE FROM login_attempts WHERE email = ?", (email,))
        return "ok", account["id"]
    db.execute("INSERT INTO login_attempts VALUES (?, ?)", (email, now))
    return "invalid", None


def start_session(db, account_id, now):
    credential = token()
    db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
    db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest(credential), account_id, now + SESSION_AGE))
    return credential


def session_account(db, credential, now):
    return db.execute(
        "SELECT a.id, a.email FROM sessions s JOIN accounts a ON a.id = s.account_id "
        "WHERE s.credential_hash = ? AND s.expires > ?", (digest(credential), now)
    ).fetchone()


def close_session(db, credential):
    db.execute("DELETE FROM sessions WHERE credential_hash = ?", (digest(credential),))

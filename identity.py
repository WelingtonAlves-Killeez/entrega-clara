"""Perfil e confirmação de e-mail da conta proprietária."""
import hmac
import secrets

from auth import digest, password_hash
from review import MailUnavailable

CODE_AGE = 600
ATTEMPTS = 5
MODES = {"hire": "Contratante", "freelance": "Freelancer"}
USAGES = {"hire": "Contratar", "freelance": "Prestar serviços", "both": "Ambos"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS account_profiles (
    account_id TEXT PRIMARY KEY REFERENCES accounts(id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('freelancer', 'empresa')),
    business TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspace_preferences (
    account_id TEXT PRIMARY KEY REFERENCES accounts(id),
    usage TEXT NOT NULL CHECK(usage IN ('hire', 'freelance', 'both')),
    last_mode TEXT CHECK(last_mode IN ('hire', 'freelance'))
);
CREATE TABLE IF NOT EXISTS confirmed_accounts (
    account_id TEXT PRIMARY KEY REFERENCES accounts(id), confirmed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS account_codes (
    account_id TEXT NOT NULL REFERENCES accounts(id), purpose TEXT NOT NULL,
    browser TEXT NOT NULL, proof TEXT NOT NULL, created INTEGER NOT NULL,
    expires INTEGER NOT NULL, attempts INTEGER NOT NULL,
    PRIMARY KEY(account_id, purpose)
);
"""


def profile_values(fields):
    name = fields.get("name", "")
    kind = fields.get("profile_kind", "")
    business = fields.get("business", "")
    if (not 2 <= len(name) <= 100 or kind not in {"freelancer", "empresa"}
            or len(business) > 120 or (kind == "empresa" and len(business) < 2)):
        return None
    return name, kind, business


def save_profile(db, account, values):
    db.execute("""INSERT INTO account_profiles VALUES (?,?,?,?)
        ON CONFLICT(account_id) DO UPDATE SET name=excluded.name,
        kind=excluded.kind, business=excluded.business""", (account, *values))


def workspace(db, account):
    row = db.execute("SELECT usage,last_mode FROM workspace_preferences WHERE account_id=?",
                     (account,)).fetchone()
    return (row["usage"], row["last_mode"]) if row else ("both", None)


def save_workspace(db, account, usage, last_mode=None):
    db.execute("""INSERT INTO workspace_preferences VALUES (?,?,?)
        ON CONFLICT(account_id) DO UPDATE SET usage=excluded.usage,last_mode=excluded.last_mode""",
        (account, usage, last_mode))


def fingerprint(key, account_id, purpose, browser, code):
    return hmac.digest(key, f"{account_id}:{purpose}:{browser}:{code}".encode("ascii"), "sha256").hex()


def issue(db, account, purpose, credential, now, key, sender):
    if sender is None:
        raise MailUnavailable()
    account_id = account["id"]
    row = db.execute("SELECT created FROM account_codes WHERE account_id=? AND purpose=?",
                     (account_id, purpose)).fetchone()
    if row and now - row["created"] < 60:
        return False
    browser = digest(credential)
    code = f"{secrets.randbelow(100_000_000):08d}"
    db.execute("""INSERT INTO account_codes VALUES (?,?,?,?,?,?,0)
        ON CONFLICT(account_id,purpose) DO UPDATE SET browser=excluded.browser,
        proof=excluded.proof, created=excluded.created, expires=excluded.expires, attempts=0""",
        (account_id, purpose, browser, fingerprint(key, account_id, purpose, browser, code), now, now + CODE_AGE))
    sender(account["email"], code)
    return True


def consume(db, account_id, purpose, credential, code, now, key):
    if len(code) != 8 or not code.isascii() or not code.isdecimal():
        return False
    browser = digest(credential)
    row = db.execute("""SELECT proof FROM account_codes WHERE account_id=? AND purpose=?
        AND browser=? AND expires>? AND attempts<?""", (account_id, purpose, browser, now, ATTEMPTS)).fetchone()
    if not row:
        return False
    if not hmac.compare_digest(row["proof"], fingerprint(key, account_id, purpose, browser, code)):
        db.execute("UPDATE account_codes SET attempts=attempts+1 WHERE account_id=? AND purpose=?", (account_id, purpose))
        return False
    db.execute("DELETE FROM account_codes WHERE account_id=? AND purpose=?", (account_id, purpose))
    return True


def confirm(db, account_id, now):
    db.execute("INSERT INTO confirmed_accounts VALUES (?,?) ON CONFLICT(account_id) DO NOTHING", (account_id, now))


def reset_password(db, account_id, password, now):
    salt = secrets.token_hex(16)
    db.execute("UPDATE accounts SET salt=?, password_hash=? WHERE id=?",
               (salt, password_hash(password, salt), account_id))
    db.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
    db.execute("DELETE FROM account_codes WHERE account_id=?", (account_id,))
    db.execute("DELETE FROM login_attempts WHERE email=(SELECT email FROM accounts WHERE id=?)", (account_id,))
    confirm(db, account_id, now)

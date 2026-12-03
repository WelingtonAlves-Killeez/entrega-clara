"""Verificação do convidado antes de exibir qualquer dado do projeto."""
import hmac
import secrets

from auth import digest

CODE_AGE = 600
RETRY_AFTER = 60
ATTEMPTS = 5
SEND_WINDOW = 900
SEND_LIMIT = 6
GRANT_AGE = 3600
BROWSER_AGE = 7 * 86400

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_codes (
    project TEXT NOT NULL REFERENCES projects(id),
    browser TEXT NOT NULL, proof TEXT NOT NULL, sent INTEGER NOT NULL,
    expires INTEGER NOT NULL, attempts INTEGER NOT NULL,
    PRIMARY KEY(project, browser)
);
CREATE TABLE IF NOT EXISTS review_sends (
    project TEXT NOT NULL REFERENCES projects(id), sent INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS review_send_project ON review_sends(project, sent);
CREATE INDEX IF NOT EXISTS review_send_age ON review_sends(sent);
CREATE TABLE IF NOT EXISTS review_grants (
    project TEXT NOT NULL REFERENCES projects(id),
    browser TEXT NOT NULL, expires INTEGER NOT NULL,
    PRIMARY KEY(project, browser)
);
CREATE INDEX IF NOT EXISTS review_grant_expiry ON review_grants(expires);
"""


class MailUnavailable(Exception):
    pass


def proof(key, project, browser, code):
    message = f'{project["id"]}:{browser}:{code}'.encode("ascii")
    return hmac.digest(key, message, "sha256").hex()


def issue(db, project, browser, now, key, send_code):
    if send_code is None:
        raise MailUnavailable()
    browser = digest(browser)
    db.execute("DELETE FROM review_sends WHERE sent<=?", (now - SEND_WINDOW,))
    db.execute("DELETE FROM review_codes WHERE expires<=?", (now,))
    current = db.execute("SELECT sent FROM review_codes WHERE project=? AND browser=?",
                         (project["id"], browser)).fetchone()
    count = db.execute("SELECT COUNT(*) FROM review_sends WHERE project=?", (project["id"],)).fetchone()[0]
    if count >= SEND_LIMIT:
        return SEND_WINDOW
    if current and now - current["sent"] < RETRY_AFTER:
        return RETRY_AFTER - (now - current["sent"])
    code = f"{secrets.randbelow(100_000_000):08d}"
    expiry = min(now + CODE_AGE, project["expires"])
    db.execute("""INSERT INTO review_codes VALUES (?,?,?,?,?,0)
        ON CONFLICT(project,browser) DO UPDATE SET
        proof=excluded.proof, sent=excluded.sent, expires=excluded.expires, attempts=0""",
        (project["id"], browser, proof(key, project, browser, code), now, expiry))
    send_code(project["client_email"], code)
    db.execute("INSERT INTO review_sends VALUES (?,?)", (project["id"], now))
    return 0


def verify(db, project, browser, code, now, key):
    if len(code) != 8 or not code.isascii() or not code.isdecimal():
        return False
    browser = digest(browser)
    current = db.execute("""SELECT * FROM review_codes
        WHERE project=? AND browser=? AND expires>? AND attempts<?""",
        (project["id"], browser, now, ATTEMPTS)).fetchone()
    if not current:
        return False
    if not hmac.compare_digest(current["proof"], proof(key, project, browser, code)):
        db.execute("UPDATE review_codes SET attempts=attempts+1 WHERE project=? AND browser=?", (project["id"], browser))
        return False
    db.execute("DELETE FROM review_codes WHERE project=? AND browser=?", (project["id"], browser))
    db.execute("DELETE FROM review_grants WHERE expires<=?", (now,))
    db.execute("""INSERT INTO review_grants VALUES (?,?,?)
        ON CONFLICT(project,browser) DO UPDATE SET expires=excluded.expires""",
        (project["id"], browser, min(now + GRANT_AGE, project["expires"])))
    return True


def allowed(db, project_id, browser, now):
    return bool(browser and db.execute(
        "SELECT 1 FROM review_grants WHERE project=? AND browser=? AND expires>?",
        (project_id, digest(browser), now),
    ).fetchone())


def revoke(db, project_id):
    db.execute("DELETE FROM review_codes WHERE project=?", (project_id,))
    db.execute("DELETE FROM review_grants WHERE project=?", (project_id,))


def demo_send(email, code):
    if email.rsplit("@", 1)[-1] not in {"example.com", "example.org", "example.net"}:
        raise MailUnavailable()
    print(f"[Caixa de teste local] {email}: {code}", flush=True)

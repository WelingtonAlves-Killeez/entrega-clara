"""Versioned project agreements and explicit acknowledgements by each party."""

import hashlib
import hmac
import re
import unicodedata

MIN_TERMS = 30
MAX_TERMS = 12_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS project_agreements (
    project TEXT NOT NULL REFERENCES projects(id),
    version INTEGER NOT NULL CHECK(version > 0),
    body TEXT NOT NULL CHECK(length(body) BETWEEN 30 AND 12000),
    sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
    created INTEGER NOT NULL,
    owner_id TEXT NOT NULL REFERENCES accounts(id),
    client_id TEXT NOT NULL REFERENCES accounts(id),
    owner_email TEXT NOT NULL,
    client_email TEXT NOT NULL,
    owner_name TEXT NOT NULL,
    client_name TEXT NOT NULL,
    owner_accepted INTEGER,
    client_accepted INTEGER,
    CHECK(owner_id <> client_id),
    CHECK(owner_accepted IS NULL OR owner_accepted >= created),
    CHECK(client_accepted IS NULL OR client_accepted >= created),
    PRIMARY KEY(project, version)
);
CREATE TRIGGER IF NOT EXISTS project_agreements_lock_terms
BEFORE UPDATE OF project, version, body, sha256, created, owner_id, client_id,
                 owner_email, client_email, owner_name, client_name ON project_agreements
BEGIN
    SELECT RAISE(ABORT, 'Published agreement terms cannot be updated');
END;
CREATE TRIGGER IF NOT EXISTS project_agreements_lock_confirmations
BEFORE UPDATE OF owner_accepted, client_accepted ON project_agreements
WHEN (OLD.owner_accepted IS NOT NULL AND NEW.owner_accepted IS NOT OLD.owner_accepted)
  OR (OLD.client_accepted IS NOT NULL AND NEW.client_accepted IS NOT OLD.client_accepted)
BEGIN
    SELECT RAISE(ABORT, 'Recorded confirmations cannot be updated');
END;
"""


class AgreementError(ValueError):
    """A user-facing error with no private contract text."""


class AgreementNotFound(AgreementError):
    """The signed-in account cannot access agreements for this project."""


class AgreementConflict(AgreementError):
    """The submitted version is no longer the current agreement."""


class InvalidAgreement(AgreementError):
    """The submitted terms or confirmation fields are invalid."""


def _participant(db, project_id, account_id):
    party = db.execute("""
        SELECT p.owner AS owner_id, buyer.id AS client_id,
               seller.email AS owner_email, buyer.email AS client_email,
               COALESCE(NULLIF(seller_profile.business, ''), seller_profile.name, seller.email) AS owner_name,
               COALESCE(NULLIF(buyer_profile.business, ''), buyer_profile.name, p.client) AS client_name
        FROM projects p
        JOIN project_clients c ON c.project = p.id
        JOIN accounts seller ON seller.id = p.owner
        JOIN accounts buyer ON buyer.id = c.account AND buyer.email = p.client_email
        JOIN confirmed_accounts verified_seller ON verified_seller.account_id = seller.id
        JOIN confirmed_accounts verified_buyer ON verified_buyer.account_id = buyer.id
        LEFT JOIN account_profiles seller_profile ON seller_profile.account_id = seller.id
        LEFT JOIN account_profiles buyer_profile ON buyer_profile.account_id = buyer.id
        WHERE p.id = ? AND seller.id <> buyer.id AND ? IN (seller.id, buyer.id)
        """, (project_id, account_id)).fetchone()
    if party is None:
        raise AgreementNotFound("Contrato indisponível para esta conta.")
    latest = db.execute("""
        SELECT * FROM project_agreements WHERE project = ? ORDER BY version DESC LIMIT 1
        """, (project_id,)).fetchone()
    if latest and (latest["owner_id"] != party["owner_id"] or latest["client_id"] != party["client_id"]
                   or latest["owner_email"] != party["owner_email"] or latest["client_email"] != party["client_email"]):
        raise AgreementNotFound("Contrato indisponível para esta conta.")
    return party, latest


def parties(db, project_id, account_id):
    party, _ = _participant(db, project_id, account_id)
    return party


def can_access(db, project_id, account_id):
    try:
        _participant(db, project_id, account_id)
    except AgreementNotFound:
        return False
    return True


def list_versions(db, project_id, account_id):
    party, _ = _participant(db, project_id, account_id)
    return db.execute("""
        SELECT * FROM project_agreements
        WHERE project = ? AND owner_id = ? AND client_id = ? AND owner_email = ? AND client_email = ?
        ORDER BY version DESC
        """, (project_id, party["owner_id"], party["client_id"],
              party["owner_email"], party["client_email"])).fetchall()


def _digest(body):
    if (not isinstance(body, str) or not MIN_TERMS <= len(body) <= MAX_TERMS
            or len(body.strip()) < MIN_TERMS
            or any(unicodedata.category(ch) in ("Cc", "Cs") and ch not in "\n\r\t" for ch in body)):
        raise InvalidAgreement(f"Escreva de {MIN_TERMS} a {MAX_TERMS} caracteres de termos válidos.")
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def publish(db, project_id, account_id, body, now):
    """Share an immutable revision; publishing never counts as confirmation."""
    party, latest = _participant(db, project_id, account_id)
    if account_id != party["owner_id"]:
        raise AgreementConflict("Só o prestador pode publicar os termos do contrato.")
    sha256 = _digest(body)
    if latest and latest["body"] == body:
        return latest
    if latest and latest["owner_accepted"] is not None and latest["client_accepted"] is not None:
        raise AgreementConflict("O contrato já foi confirmado. Use um aditivo para novas condições.")
    version = latest["version"] + 1 if latest else 1
    db.execute("""
        INSERT INTO project_agreements
            (project, version, body, sha256, created, owner_id, client_id, owner_email, client_email, owner_name, client_name)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (project_id, version, body, sha256, now, party["owner_id"], party["client_id"],
              party["owner_email"], party["client_email"], party["owner_name"], party["client_name"]))
    return db.execute("SELECT * FROM project_agreements WHERE project = ? AND version = ?",
                      (project_id, version)).fetchone()


def confirm(db, project_id, account_id, version, sha256, now):
    """Confirm the exact latest revision without changing an earlier acknowledgement.

    Call both mutation functions in the application's write transaction.
    """
    party, latest = _participant(db, project_id, account_id)
    if isinstance(version, str) and re.fullmatch(r"[1-9][0-9]{0,17}", version):
        version = int(version)
    if (type(version) is not int or not 1 <= version <= 10**18 or not isinstance(sha256, str)
            or not re.fullmatch(r"[a-f0-9]{64}", sha256)):
        raise InvalidAgreement("Confira a versão do contrato antes de confirmar.")
    if latest is None or latest["version"] != version or not hmac.compare_digest(latest["sha256"], sha256):
        raise AgreementConflict("Os termos mudaram. Confira a versão atual antes de confirmar.")
    column = "owner_accepted" if account_id == party["owner_id"] else "client_accepted"
    if latest[column] is not None:
        return latest
    db.execute(f"UPDATE project_agreements SET {column} = ? WHERE project = ? AND version = ?",
               (max(now, latest["created"]), project_id, version))
    return db.execute("SELECT * FROM project_agreements WHERE project = ? AND version = ?",
                      (project_id, version)).fetchone()

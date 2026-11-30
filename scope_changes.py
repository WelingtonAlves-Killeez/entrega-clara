"""Separate, versioned amendments to the terms of a linked project."""

import re
from datetime import date

SCHEMA = """
CREATE TABLE IF NOT EXISTS scope_changes (
    project TEXT NOT NULL REFERENCES projects(id),
    version INTEGER NOT NULL CHECK(version > 0),
    author TEXT NOT NULL REFERENCES accounts(id),
    scope TEXT NOT NULL CHECK(length(scope) BETWEEN 1 AND 4000),
    due TEXT NOT NULL,
    cents INTEGER NOT NULL CHECK(cents > 0),
    terms TEXT NOT NULL CHECK(length(terms) <= 2000),
    status TEXT NOT NULL CHECK(status IN ('pending', 'accepted', 'declined')),
    proposed INTEGER NOT NULL,
    decided INTEGER,
    decided_by TEXT REFERENCES accounts(id),
    CHECK((status = 'pending' AND decided IS NULL AND decided_by IS NULL) OR
          (status IN ('accepted', 'declined') AND decided IS NOT NULL AND
           decided_by IS NOT NULL AND decided_by <> author)),
    PRIMARY KEY(project, version)
);
CREATE UNIQUE INDEX IF NOT EXISTS scope_changes_one_pending
    ON scope_changes(project) WHERE status = 'pending';
"""


class ChangeNotFound(Exception):
    """This actor cannot see amendments for this project."""


class ChangeConflict(Exception):
    """The requested transition is not available for the current amendment."""


class InvalidChange(ValueError):
    """One or more proposed terms or decision fields are invalid."""


def _require_participant(db, project_id, actor_id):
    # A linked review and a verified email match are required on both writes and reads.
    row = db.execute("""
        SELECT p.owner, c.account
        FROM projects p
        JOIN project_clients c ON c.project = p.id
        JOIN accounts buyer ON buyer.id = c.account AND buyer.email = p.client_email
        JOIN confirmed_accounts confirmed_owner ON confirmed_owner.account_id = p.owner
        JOIN confirmed_accounts confirmed_buyer ON confirmed_buyer.account_id = c.account
        WHERE p.id = ? AND p.owner <> c.account
          AND (? = p.owner OR ? = c.account)
        """, (project_id, actor_id, actor_id)).fetchone()
    if row is None:
        raise ChangeNotFound("Alterações indisponíveis para esta conta.")


def _validate_terms(values):
    if not isinstance(values, (tuple, list)) or len(values) != 4:
        raise InvalidChange("Informe o escopo, o prazo e um valor válido.")
    scope, due, cents, terms = values
    if not (isinstance(scope, str) and 1 <= len(scope.strip()) <= 4000 and len(scope) <= 4000
            and isinstance(terms, str) and len(terms) <= 2000
            and isinstance(due, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", due)
            and type(cents) is int and 1 <= cents <= 9_999_999_999):
        raise InvalidChange("Informe o escopo, o prazo e um valor válido.")
    try:
        date.fromisoformat(due)
    except ValueError:
        raise InvalidChange("Informe uma data de entrega válida.") from None
    return scope.strip(), due, cents, terms.strip()


def list_changes(db, project_id, actor_id):
    _require_participant(db, project_id, actor_id)
    return db.execute("""
        SELECT * FROM scope_changes WHERE project = ? ORDER BY version DESC
        """, (project_id,)).fetchall()


def propose(db, project_id, actor_id, values, now):
    """Propose in an existing write transaction; the author endorses these terms."""
    _require_participant(db, project_id, actor_id)
    scope, due, cents, terms = _validate_terms(values)
    latest = db.execute("""
        SELECT version, status FROM scope_changes WHERE project = ?
        ORDER BY version DESC LIMIT 1
        """, (project_id,)).fetchone()
    if latest and latest["status"] == "pending":
        raise ChangeConflict("Já existe uma alteração aguardando resposta.")
    version = latest["version"] + 1 if latest else 1
    db.execute("""
        INSERT INTO scope_changes (project, version, author, scope, due, cents, terms, status, proposed)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """, (project_id, version, actor_id, scope, due, cents, terms, now))
    return version


def decide(db, project_id, actor_id, version, decision, now):
    """Only the other party can decide the pending version, once."""
    _require_participant(db, project_id, actor_id)
    if isinstance(version, str) and re.fullmatch(r"[1-9][0-9]{0,17}", version):
        version = int(version)
    if type(version) is not int or not 1 <= version <= 10**18 or decision not in ("accepted", "declined"):
        raise InvalidChange("Confira a versão e a resposta da alteração.")
    pending = db.execute("""
        SELECT author FROM scope_changes WHERE project = ? AND version = ? AND status = 'pending'
        """, (project_id, version)).fetchone()
    if pending is None:
        raise ChangeConflict("Essa alteração já foi respondida ou não é a versão pendente.")
    if pending["author"] == actor_id:
        raise ChangeConflict("A outra parte precisa responder à alteração.")
    db.execute("""
        UPDATE scope_changes SET status = ?, decided = ?, decided_by = ?
        WHERE project = ? AND version = ? AND status = 'pending'
        """, (decision, now, actor_id, project_id, version))

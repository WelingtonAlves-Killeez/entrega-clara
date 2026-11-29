"""Review links signed with a key kept separately from SQLite."""
import hashlib
import hmac
import os
from pathlib import Path
import secrets


def load_key(dbfile):
    path = Path(str(dbfile) + ".invite-key")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "wb") as keyfile:
            keyfile.write(secrets.token_bytes(32))
    key = path.read_bytes()
    if len(key) != 32:
        raise ValueError("Chave de convites inválida. Não sobrescreva a chave sem renovar os convites.")
    return key


def identifier(key, project):
    pid = project["id"]
    message = f'{pid}:{project["invite_seed"]}'.encode("ascii")
    proof = hmac.new(key, message, hashlib.sha256).hexdigest()[:40]
    return pid + proof


def matches(key, project, presented):
    return hmac.compare_digest(identifier(key, project), presented)

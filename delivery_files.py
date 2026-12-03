"""Private, immutable attachments for one delivery version."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from email import policy
from email.message import Message
from email.parser import HeaderParser
from itertools import islice
from urllib.parse import quote

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_BODY_BYTES = MAX_FILE_BYTES + 64 * 1024
MAX_PROJECT_BYTES = 25 * 1024 * 1024
MAX_ACCOUNT_BYTES = 100 * 1024 * 1024
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS delivery_files (
    project TEXT NOT NULL,
    version INTEGER NOT NULL,
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    data BLOB NOT NULL CHECK(length(data) BETWEEN 1 AND 5242880),
    PRIMARY KEY(project, version),
    FOREIGN KEY(project, version) REFERENCES deliveries(project, version)
);
"""

_BOUNDARY = re.compile(r"[0-9A-Za-z'()+_,./:=? -]{1,70}")
_TEXT_BYTES = {"csrf": 512, "link": 6000, "note": 4000,
               "material_kind": 32, "video_url": 6000, "release_ref": 480}
_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}


class UploadError(ValueError):
    """A user-facing form error without any uploaded data in the message."""


@dataclass(frozen=True)
class Upload:
    name: str
    data: bytes = field(repr=False)

    @property
    def sha256(self):
        return hashlib.sha256(self.data).hexdigest()


def _filename(value):
    basename = value.replace("\\", "/").rsplit("/", 1)[-1]
    normalized = unicodedata.normalize("NFC", basename)
    # Avoid control characters, directional formatting, and Windows path syntax.
    cleaned = "".join(ch if ch.isalnum() or ch in " ._()-" else "_"
                      for ch in normalized if not unicodedata.category(ch).startswith("C")).strip(" .")
    stem, dot, suffix = cleaned.rpartition(".")
    if not dot or not stem or ("." + suffix.lower()) not in (*_SIGNATURES, ".txt"):
        raise UploadError("Use um arquivo PDF, PNG, JPEG ou TXT.")
    return f"{stem[:100].rstrip(' .')}.{suffix.lower()}"


def _validate(name, data):
    if not data or len(data) > MAX_FILE_BYTES:
        raise UploadError("Envie um arquivo com conteúdo e de até 5 MiB.")
    if name.endswith(".txt"):
        try:
            value = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise UploadError("Use um arquivo de texto em UTF-8.") from None
        if any((ord(ch) < 32 and ch not in "\t\r\n") or 127 <= ord(ch) <= 159 for ch in value):
            raise UploadError("O conteúdo não corresponde a um arquivo de texto.")
    elif not data.startswith(_SIGNATURES["." + name.rsplit(".", 1)[-1]]):
        raise UploadError("O conteúdo não corresponde ao formato indicado pelo nome do arquivo.")
    return Upload(name, data)


def parse_multipart(content_type, body):
    """Read the browser form after the caller enforces Content-Length and its limit."""
    if len(body) > MAX_BODY_BYTES:
        raise UploadError("A entrega é grande demais. O limite é de 5 MiB por arquivo.")
    if (not content_type.isascii() or len(content_type) > 256
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in content_type)):
        raise UploadError("Não foi possível ler o formulário de entrega.")
    header = Message(policy=policy.default)
    header["Content-Type"] = content_type
    header_value = header["Content-Type"]
    boundary = header.get_boundary()
    if (header.get_content_type() != "multipart/form-data" or header_value.defects
            or not boundary or not _BOUNDARY.fullmatch(boundary) or boundary.endswith(" ")):
        raise UploadError("Não foi possível ler o formulário de entrega.")

    delimiter = re.compile(rb"(?:\A|\r\n)--" + re.escape(boundary.encode("ascii"))
                           + rb"(?P<closing>--)?(?:\r\n|\Z)")
    max_markers = len(_TEXT_BYTES) + 2  # form fields, optional file, closing delimiter
    markers = list(islice(delimiter.finditer(body), max_markers + 1))
    if (not 2 <= len(markers) <= max_markers or markers[0].start() != 0
            or markers[-1].end() != len(body) or not markers[-1].group("closing")
            or any(marker.group("closing") for marker in markers[:-1])):
        raise UploadError("Não foi possível ler o formulário de entrega.")

    fields = {}
    upload = None
    seen = set()
    for first, following in zip(markers, markers[1:]):
        # Only parse simple headers, not a recursive MIME message.
        start = first.end()
        end = body.find(b"\r\n\r\n", start, min(start + 4096, following.start()))
        if end < 0:
            raise UploadError("Não foi possível ler o formulário de entrega.")
        try:
            headers = body[start:end].decode("utf-8")
        except UnicodeDecodeError:
            raise UploadError("Não foi possível ler o nome do arquivo.") from None
        part = HeaderParser(policy=policy.default).parsestr(headers + "\r\n\r\n")
        disposition = part["Content-Disposition"]
        name = part.get_param("name", header="Content-Disposition")
        if (part.defects or disposition is None or disposition.defects
                or len(part.get_all("Content-Disposition")) != 1
                or part.get_content_disposition() != "form-data"
                or part.get("Content-Transfer-Encoding") is not None
                or name not in (*_TEXT_BYTES, "attachment") or name in seen):
            raise UploadError("Não foi possível ler o formulário de entrega.")
        seen.add(name)
        data = body[end + 4:following.start()]
        filename = part.get_filename()
        if name == "attachment":
            if filename == "" and not data:
                continue
            if not filename:
                raise UploadError("Selecione um arquivo para anexar à entrega.")
            upload = _validate(_filename(filename), data)
        else:
            if filename is not None or len(data) > _TEXT_BYTES[name]:
                raise UploadError("Um campo do formulário não está válido ou é longo demais.")
            try:
                fields[name] = data.decode("utf-8").strip()
            except UnicodeDecodeError:
                raise UploadError("Não foi possível ler o texto do formulário.") from None
    return fields, upload


def has_capacity(db, project_id, account, size):
    # Check and save under the application's same write transaction.
    project_bytes, account_bytes, total_bytes = db.execute("""
        SELECT COALESCE(SUM(CASE WHEN f.project=? THEN length(f.data) ELSE 0 END), 0),
               COALESCE(SUM(CASE WHEN p.owner=? THEN length(f.data) ELSE 0 END), 0),
               COALESCE(SUM(length(f.data)), 0)
        FROM delivery_files f JOIN projects p ON p.id=f.project
    """, (project_id, account)).fetchone()
    return (project_bytes + size <= MAX_PROJECT_BYTES
            and account_bytes + size <= MAX_ACCOUNT_BYTES
            and total_bytes + size <= MAX_TOTAL_BYTES)


def store(db, project_id, version, upload):
    db.execute("INSERT INTO delivery_files VALUES (?,?,?,?,?)",
               (project_id, version, upload.name, upload.sha256, upload.data))


def lookup(db, project_id, version):
    return db.execute("SELECT project, version, name, sha256, data FROM delivery_files "
                      "WHERE project=? AND version=?", (project_id, version)).fetchone()


def metadata(db, project_id, version):
    return db.execute("SELECT name, sha256, length(data) AS size FROM delivery_files "
                      "WHERE project=? AND version=?", (project_id, version)).fetchone()


def download_headers(row):
    """Call only after the application verified access to this delivery."""
    name = row["name"]
    fallback = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    fallback = re.sub(r"[^a-zA-Z0-9 ._()-]", "_", fallback)
    if not fallback or fallback.startswith("."):
        fallback = "entrega." + name.rsplit(".", 1)[-1]
    return [
        ("Content-Type", "application/octet-stream"),
        ("Content-Disposition", f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(name, safe="")}'),
        ("X-Content-Type-Options", "nosniff"),
        ("Cache-Control", "no-store"),
    ]

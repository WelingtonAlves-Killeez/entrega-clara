from contextlib import closing
from io import BytesIO
import hashlib
import sqlite3
import unittest
from unittest.mock import patch

import delivery_files as files


BOUNDARY = "EntregaClara-Test"
CONTENT_TYPE = f'multipart/form-data; boundary="{BOUNDARY}"'


def form(*entries):
    wire = BytesIO()
    for name, data, filename in entries:
        disposition = f'Content-Disposition: form-data; name="{name}"'
        if filename is not None:
            disposition += f'; filename="{filename}"'
        wire.write(f"--{BOUNDARY}\r\n{disposition}\r\n\r\n".encode())
        wire.write(data + b"\r\n")
    wire.write(f"--{BOUNDARY}--\r\n".encode())
    return wire.getvalue()


class DeliveryFileTests(unittest.TestCase):
    def test_pdf_bytes_are_unchanged_and_have_digest(self):
        pdf = b"%PDF-1.7\r\nfixture\r\n%%EOF\r\n"
        fields, upload = files.parse_multipart(CONTENT_TYPE, form(
            ("csrf", b" form-token ", None),
            ("note", "Versão inicial".encode(), None),
            ("link", b"", None),
            ("attachment", pdf, "Material versão 1.PDF"),
        ))
        self.assertEqual(fields, {"csrf": "form-token", "note": "Versão inicial", "link": ""})
        self.assertEqual(upload.name, "Material versão 1.pdf")
        self.assertEqual(upload.data, pdf)
        self.assertEqual(upload.sha256, hashlib.sha256(pdf).hexdigest())

    def test_blank_file_input_allows_link_only(self):
        fields, upload = files.parse_multipart(CONTENT_TYPE, form(
            ("link", b"https://example.com/document", None), ("attachment", b"", "")))
        self.assertEqual(fields["link"], "https://example.com/document")
        self.assertIsNone(upload)

    def test_filename_loses_browser_directory(self):
        _, upload = files.parse_multipart(CONTENT_TYPE, form(("attachment", b"ok", "folder/plano.txt")))
        self.assertEqual(upload.name, "plano.txt")

    def test_allowed_formats_and_size(self):
        for name, payload in [
            ("image.png", b"\x89PNG\r\n\x1a\nsample"),
            ("image.jpeg", b"\xff\xd8\xffsample"),
            ("text.txt", "Descrição\n".encode()),
        ]:
            with self.subTest(format=name):
                _, upload = files.parse_multipart(CONTENT_TYPE, form(("attachment", payload, name)))
                self.assertEqual(upload.data, payload)
        for name, payload in [
            ("file.html", b"<html>"),
            ("sample.zip", b"PK\x05\x06sample"),
            ("image.png", b"not a PNG"),
            ("empty.txt", b""),
            ("binary.txt", b"\x00\x01"),
            ("large.pdf", b"%PDF-" + b"a" * files.MAX_FILE_BYTES),
        ]:
            with self.subTest(format=name), self.assertRaises(files.UploadError):
                files.parse_multipart(CONTENT_TYPE, form(("attachment", payload, name)))
        with self.assertRaises(files.UploadError):
            files.parse_multipart(CONTENT_TYPE, b"a" * (files.MAX_BODY_BYTES + 1))

    def test_capacity_is_shared_across_projects_and_separated_by_account(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE projects (id TEXT, owner TEXT)")
            db.execute("CREATE TABLE deliveries (project TEXT, version INTEGER, PRIMARY KEY(project, version))")
            db.executescript(files.SCHEMA)
            db.executemany("INSERT INTO projects VALUES (?,?)", [
                ("one", "alice"), ("two", "alice"), ("three", "bob"),
            ])
            files.store(db, "one", 1, files.Upload("one.txt", b"1234"))
            files.store(db, "three", 1, files.Upload("three.txt", b"123"))
            with patch.multiple(files, MAX_PROJECT_BYTES=5, MAX_ACCOUNT_BYTES=7, MAX_TOTAL_BYTES=10):
                self.assertTrue(files.has_capacity(db, "one", "alice", 1))
                self.assertFalse(files.has_capacity(db, "one", "alice", 2))
                self.assertTrue(files.has_capacity(db, "two", "alice", 3))
                self.assertFalse(files.has_capacity(db, "two", "alice", 4))
                self.assertTrue(files.has_capacity(db, "three", "bob", 2))
            with patch.multiple(files, MAX_PROJECT_BYTES=9, MAX_ACCOUNT_BYTES=9, MAX_TOTAL_BYTES=8):
                self.assertFalse(files.has_capacity(db, "two", "alice", 2))

    def test_truncated_duplicate_and_unknown_fields_are_rejected(self):
        valid = form(("csrf", b"token", None))
        for body in [valid[:-5], form(("csrf", b"token", None), ("csrf", b"other", None)),
                     form(("unknown", b"none", None))]:
            with self.subTest(body=body), self.assertRaises(files.UploadError):
                files.parse_multipart(CONTENT_TYPE, body)

    def test_bytes_cannot_be_replaced_and_download_uses_attachment(self):
        _, upload = files.parse_multipart(CONTENT_TYPE, form(("attachment", "Olá".encode(), "Orçamento.txt")))
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("CREATE TABLE deliveries (project TEXT, version INTEGER, PRIMARY KEY(project, version))")
            db.executescript(files.SCHEMA)
            db.execute("INSERT INTO deliveries VALUES ('demo', 1)")
            files.store(db, "demo", 1, upload)
            row = files.lookup(db, "demo", 1)
            self.assertEqual(row["data"], upload.data)
            self.assertEqual(files.metadata(db, "demo", 1)["size"], len(upload.data))
            self.assertIsNone(files.lookup(db, "other", 1))
            with self.assertRaises(sqlite3.IntegrityError):
                files.store(db, "demo", 1, upload)
            with self.assertRaises(sqlite3.IntegrityError):
                files.store(db, "demo", 2, upload)
            headers = dict(files.download_headers(row))
            self.assertEqual(headers["Content-Type"], "application/octet-stream")
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertIn('attachment; filename="Orcamento.txt"', headers["Content-Disposition"])
            self.assertIn("filename*=UTF-8''Or%C3%A7amento.txt", headers["Content-Disposition"])


if __name__ == "__main__":
    unittest.main()

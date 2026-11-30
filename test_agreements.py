import hashlib
import sqlite3
import unittest

import agreements
import auth
import identity


class ContractTests(unittest.TestCase):
    TERMS = "  Entregar relatório técnico.\nUma rodada de revisão.  "
    CHANGED_TERMS = "Entregar relatório e demonstração técnica de 30 minutos."

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
        """ + auth.SCHEMA + identity.SCHEMA + """
            CREATE TABLE projects (id TEXT PRIMARY KEY, owner TEXT, client TEXT, client_email TEXT);
            CREATE TABLE project_clients (project TEXT PRIMARY KEY, account TEXT);
        """ + agreements.SCHEMA)
        self.seller = "seller"
        self.buyer = "buyer"
        self.other = "other"
        self.project = "project"
        self.buyer_email = "client@example.com"
        self.db.executemany("INSERT INTO accounts VALUES (?, ?, 'fixture', 'fixture', 1)", [
            (self.seller, "seller@example.com"), (self.buyer, self.buyer_email), (self.other, "other@example.com")
        ])
        for account in (self.seller, self.buyer, self.other):
            identity.confirm(self.db, account, 1)
        identity.save_profile(self.db, self.seller, ("Ana", "freelancer", ""))
        identity.save_profile(self.db, self.buyer, ("Bruno", "empresa", "Equipe Exemplo"))
        self.db.execute("INSERT INTO projects VALUES (?, ?, ?, ?)",
                        (self.project, self.seller, "Equipe", self.buyer_email))
        self.db.execute("INSERT INTO project_clients VALUES (?, ?)", (self.project, self.buyer))

    def publish(self, body=None, actor=None, now=10):
        return agreements.publish(self.db, self.project, actor or self.seller,
                                  self.TERMS if body is None else body, now)

    def confirm(self, version, actor, now=20, digest=None):
        return agreements.confirm(self.db, self.project, actor, version["version"],
                                  version["sha256"] if digest is None else digest, now)

    def list_versions(self, actor):
        return agreements.list_versions(self.db, self.project, actor)

    def test_published_body_hash_and_names_are_stored_exactly(self):
        version = self.publish()
        self.assertEqual(version["body"], self.TERMS)
        self.assertEqual(version["sha256"], hashlib.sha256(self.TERMS.encode("utf-8")).hexdigest())
        self.assertEqual((version["owner_name"], version["client_name"]), ("Ana", "Equipe Exemplo"))
        self.assertEqual((version["owner_accepted"], version["client_accepted"]), (None, None))
        identity.save_profile(self.db, self.seller, ("Novo nome", "freelancer", ""))
        self.assertEqual(self.list_versions(self.buyer)[0]["owner_name"], "Ana")
        self.assertEqual(self.publish(now=11)["created"], 10)
        self.assertEqual(len(self.list_versions(self.seller)), 1)

    def test_only_current_verified_linked_parties_have_access(self):
        version = self.publish()
        for action in (
            lambda: self.list_versions(self.other),
            lambda: self.publish(actor=self.other),
            lambda: self.confirm(version, self.other),
        ):
            with self.assertRaises(agreements.AgreementNotFound):
                action()
        with self.assertRaises(agreements.AgreementConflict):
            self.publish(actor=self.buyer)
        self.assertFalse(agreements.can_access(self.db, self.project, self.other))
        self.db.execute("DELETE FROM confirmed_accounts WHERE account_id = ?", (self.buyer,))
        with self.assertRaises(agreements.AgreementNotFound):
            self.confirm(version, self.buyer)
        identity.confirm(self.db, self.buyer, 12)
        self.db.execute("UPDATE projects SET client_email = ? WHERE id = ?", ("other@example.com", self.project))
        self.assertFalse(agreements.can_access(self.db, self.project, self.buyer))
        self.db.execute("UPDATE project_clients SET account = ? WHERE project = ?", (self.other, self.project))
        with self.assertRaises(agreements.AgreementNotFound):
            self.list_versions(self.other)

    def test_old_version_and_mismatched_digest_cannot_be_confirmed(self):
        first = self.publish()
        signed = self.confirm(first, self.seller)
        self.assertEqual(signed["owner_accepted"], 20)
        second = self.publish(self.CHANGED_TERMS, now=21)
        self.assertEqual(second["version"], 2)
        self.assertIsNone(second["owner_accepted"])
        self.assertIsNone(second["client_accepted"])
        with self.assertRaises(agreements.AgreementConflict):
            self.confirm(first, self.buyer)
        with self.assertRaises(agreements.AgreementConflict):
            self.confirm(second, self.buyer, digest=first["sha256"])
        current, previous = self.list_versions(self.buyer)
        self.assertEqual(previous["owner_accepted"], 20)
        self.assertIsNone(previous["client_accepted"])
        self.assertIsNone(current["client_accepted"])

    def test_separate_confirmations_lock_terms_and_preserve_first_timestamps(self):
        version = self.publish()
        buyer = agreements.confirm(self.db, self.project, self.buyer, "1", version["sha256"], 20)
        self.assertEqual(buyer["client_accepted"], 20)
        self.assertIsNone(buyer["owner_accepted"])
        final = self.confirm(version, self.seller, now=21)
        self.assertEqual((final["owner_accepted"], final["client_accepted"]), (21, 20))
        self.assertEqual(self.confirm(version, self.buyer, now=22)["client_accepted"], 20)
        with self.assertRaises(agreements.AgreementConflict):
            self.publish(self.CHANGED_TERMS, now=23)
        self.assertEqual(self.list_versions(self.seller)[0]["sha256"], final["sha256"])

    def test_database_guards_terms_and_acceptance_metadata(self):
        version = self.publish()
        self.confirm(version, self.seller)
        for mutation in ("body = 'alteração feita sem publicar uma versão'",
                         "owner_accepted = NULL", "owner_accepted = 200"):
            with self.subTest(mutation=mutation), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("UPDATE project_agreements SET " + mutation + " WHERE project = ?", (self.project,))
        row = self.list_versions(self.seller)[0]
        self.assertEqual((row["body"], row["owner_accepted"]), (self.TERMS, 20))

    def test_invalid_terms_or_confirmation_do_not_write(self):
        for body in ("Curto", " " * 100, "x" * 12001, "início" * 30 + "\x00"):
            with self.subTest(length=len(body)), self.assertRaises(agreements.InvalidAgreement):
                self.publish(body)
        self.assertEqual(self.list_versions(self.buyer), [])
        version = self.publish()
        with self.assertRaises(agreements.InvalidAgreement):
            self.confirm(version, self.buyer, digest="inválido")
        self.assertIsNone(self.list_versions(self.buyer)[0]["client_accepted"])


if __name__ == "__main__":
    unittest.main()

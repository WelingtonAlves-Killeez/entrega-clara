from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import App
import auth
import identity
import scope_changes


class ScopeChangesTests(unittest.TestCase):
    terms = ("Criar uma página adicional", "2027-06-05", 50_000, "Uma rodada de revisão")

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = App(Path(folder.name) / "demo.sqlite3")
        ctx = app.db()
        self.db = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.db.executescript(scope_changes.SCHEMA)
        self.freelancer = auth.create_account(self.db, "freelancer@example.com", "t3ste-participante", 1)
        self.buyer = auth.create_account(self.db, "contratante@example.com", "t3ste-participante", 1)
        self.observer = auth.create_account(self.db, "observador@example.com", "t3ste-participante", 1)
        for actor in (self.freelancer, self.buyer, self.observer):
            identity.confirm(self.db, actor, 2)
        self.project = "1" * 24
        self.db.execute("""
            INSERT INTO projects(id, owner, title, client, invite_seed, expires, created, client_email)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (self.project, self.freelancer, "Projeto original", "Contratante", "seed", 100, 1,
                  "contratante@example.com"))
        self.db.execute("INSERT INTO project_clients VALUES (?, ?, ?)", (self.project, self.buyer, 1))
        self.db.execute("""
            INSERT INTO proposal_versions(project, version, scope, due, cents, terms, shared,
                                          owner_accepted, client_accepted)
            VALUES (?, 1, ?, ?, ?, '', 1, 2, 3)
            """, (self.project, "Escopo inicial", "2027-01-01", 10_000))

    def propose(self, actor=None, terms=None):
        return scope_changes.propose(self.db, self.project, actor or self.freelancer,
                                     terms if terms is not None else self.terms, 10)

    def decide(self, actor, version, decision):
        return scope_changes.decide(self.db, self.project, actor, version, decision, 12)

    def test_an_accepted_amendment_preserves_original_and_prior_decisions(self):
        self.assertEqual(self.propose(), 1)
        self.decide(self.buyer, "1", "accepted")
        self.assertEqual(self.propose(self.buyer, ("Aditivo 2", "2027-07-03", 1200, "")), 2)
        self.decide(self.freelancer, 2, "declined")
        for actor in (self.freelancer, self.buyer):
            rows = scope_changes.list_changes(self.db, self.project, actor)
            self.assertEqual([(r["version"], r["status"]) for r in rows], [(2, "declined"), (1, "accepted")])
            self.assertEqual(rows[1]["decided_by"], self.buyer)
            self.assertEqual(rows[1]["cents"], self.terms[2])
        original = self.db.execute("SELECT scope, cents FROM proposal_versions").fetchone()
        self.assertEqual(tuple(original), ("Escopo inicial", 10_000))

    def test_only_other_party_can_decide_the_pending_version(self):
        self.propose()
        with self.assertRaises(scope_changes.ChangeConflict):
            self.propose(self.buyer)
        with self.assertRaises(scope_changes.ChangeConflict):
            self.decide(self.freelancer, 1, "accepted")
        with self.assertRaises(scope_changes.ChangeConflict):
            self.decide(self.buyer, 2, "accepted")
        self.decide(self.buyer, 1, "declined")
        with self.assertRaises(scope_changes.ChangeConflict):
            self.decide(self.buyer, 1, "accepted")

    def test_an_outsider_cannot_read_or_change_and_recipient_is_revalidated(self):
        self.propose()
        with self.assertRaises(scope_changes.ChangeNotFound):
            scope_changes.list_changes(self.db, self.project, self.observer)
        with self.assertRaises(scope_changes.ChangeNotFound):
            self.propose(self.observer)
        with self.assertRaises(scope_changes.ChangeNotFound):
            self.decide(self.observer, 1, "accepted")
        self.db.execute("UPDATE projects SET client_email = 'novo@example.com' WHERE id = ?", (self.project,))
        with self.assertRaises(scope_changes.ChangeNotFound):
            self.decide(self.buyer, 1, "accepted")
        self.assertEqual(self.db.execute("SELECT status FROM scope_changes").fetchone()[0], "pending")

    def test_invalid_terms_leave_no_pending_record(self):
        for values in (
            (" ", "2027-01-01", 100, ""), ("Página", "2027-02-30", 100, ""),
            ("Página", "2027-01-01", 0, ""), ("Página", "2027-01-01", True, ""),
        ):
            with self.subTest(values=values), self.assertRaises(scope_changes.InvalidChange):
                self.propose(terms=values)
        self.assertEqual(scope_changes.list_changes(self.db, self.project, self.freelancer), [])


if __name__ == "__main__":
    unittest.main()

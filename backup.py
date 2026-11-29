"""Cópias consistentes e restauração local do SQLite."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3

from auth import token

EPHEMERAL = ("sessions", "login_attempts", "review_codes", "review_grants", "review_sends", "account_codes")


def copy_database(source, destination):
    source = Path(source).resolve(strict=True)
    destination = Path(destination).absolute()
    with destination.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin:
            with closing(sqlite3.connect(destination)) as copy:
                origin.backup(copy)
                with copy:
                    tables = {row[0] for row in copy.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    if not {"projects", "deliveries"} <= tables:
                        raise ValueError("O arquivo não é um banco do Entrega Clara.")
                    for table in EPHEMERAL:
                        if table in tables:
                            copy.execute(f"DELETE FROM {table}")
                    ids = copy.execute("SELECT id FROM projects").fetchall()
                    columns = {row[1] for row in copy.execute("PRAGMA table_info(projects)")}
                    field = "invite_seed" if "invite_seed" in columns else "token"
                    copy.executemany(f"UPDATE projects SET {field}=?, expires=0 WHERE id=?",
                                     ((token(), project_id) for project_id, in ids))
                copy.execute("PRAGMA journal_mode=DELETE")
                copy.execute("VACUUM")
                if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("A verificação de integridade do banco falhou.")
    except (sqlite3.Error, OSError, ValueError):
        destination.unlink(missing_ok=True)
        raise
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("criar", "restaurar"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        copy_database(args.source, args.destination)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Não foi possível {args.operation} a cópia: {error}\n")
    print("Cópia verificada. Abra-a explicitamente com --db. Sessões e convites precisam ser renovados.")


if __name__ == "__main__":
    main()

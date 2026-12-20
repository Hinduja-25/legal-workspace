"""Restore the starting demo state in the database named by DATABASE_URL.

    python -m scripts.reset --yes

1. Empties every application table (schema and migrations are kept).
2. Loads firms, clients, cases, users and memberships from sample_data/seed_data.json.
3. Imports the original documents listed in sample_data/source_manifest.json after
   checking their SHA-256 hashes. The later Sahyadri agreement (07) is held back for the
   source-replacement check unless --include-replacements is given.
4. Creates the `main` draft (revision r1) of every Word document.
"""

import argparse
import os
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app import models  # noqa: F401  (registers every table on Base.metadata)
from app.config import settings
from app.database import Base, engine
from app.storage import cipher
from scripts.import_documents import import_sources
from scripts.seed import DEFAULT_DEMO_PASSWORD, seed_database

SAMPLE_DATA = Path(__file__).resolve().parents[2] / "sample_data"


def reset_database(password: str, include_replacements: bool = False) -> None:
    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    seed_database(SAMPLE_DATA / "seed_data.json", password)
    inserted, _ = import_sources(SAMPLE_DATA / "source_manifest.json", cipher(), include_replacements)
    print(f"Imported {inserted} source documents and created their main drafts.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset the local workspace to its starting demo state.")
    parser.add_argument("--yes", action="store_true", help="Confirm that all local workspace data is deleted.")
    parser.add_argument("--password", help=f"Demo account password (default: DEMO_PASSWORD or {DEFAULT_DEMO_PASSWORD}).")
    parser.add_argument("--include-replacements", action="store_true",
                        help="Also import the later Sahyadri agreement as source v2.")
    args = parser.parse_args()

    database = make_url(settings.database_url).database
    if not args.yes:
        parser.error(f"This deletes all data in database '{database}'. Run again with --yes.")
    reset_database(args.password or os.environ.get("DEMO_PASSWORD") or DEFAULT_DEMO_PASSWORD,
                   args.include_replacements)
    print(f"Database '{database}' reset.")


if __name__ == "__main__":
    main()

import argparse
import json
import os
from getpass import getpass
from pathlib import Path

from pwdlib import PasswordHash
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Client, Firm, Matter, MatterMembership, User

# Local demo accounts only. Documented in the README; never a real credential.
DEFAULT_DEMO_PASSWORD = "LegalDemo#2026"


def seed_database(seed_path: Path, demo_password: str) -> None:
    data = json.loads(seed_path.read_text(encoding="utf-8"))
    # One hash for the shared demo password keeps resets fast.
    password_hash = PasswordHash.recommended().hash(demo_password)

    with SessionLocal.begin() as session:
        if session.scalar(select(Firm.id).limit(1)) is not None:
            raise SystemExit("Firms already exist. Use `python -m scripts.reset --yes` to start again.")

        firms = {
            row["id"]: Firm(name=row["name"])
            for row in data["firms"]
        }
        session.add_all(firms.values())
        session.flush()

        clients = {
            row["id"]: Client(
                name=row["name"],
                firm_id=firms[row["firm_id"]].id,
            )
            for row in data["clients"]
        }
        users = {
            row["id"]: User(
                name=row["name"],
                email=row["email"].strip().lower(),
                firm_id=firms[row["firm_id"]].id,
                password_hash=password_hash,
            )
            for row in data["users"]
        }
        session.add_all(clients.values())
        session.add_all(users.values())
        session.flush()

        matters = {
            row["id"]: Matter(
                code=row["id"],
                name=row["name"],
                firm_id=firms[row["firm_id"]].id,
                client_id=clients[row["client_id"]].id,
            )
            for row in data["matters"]
        }
        session.add_all(matters.values())
        session.flush()

        memberships = []
        for row in data["matter_memberships"]:
            user = users[row["user_id"]]
            matter = matters[row["matter_id"]]
            memberships.append(
                MatterMembership(
                    firm_id=matter.firm_id,
                    user_id=user.id,
                    matter_id=matter.id,
                    role=row["role"],
                )
            )
        session.add_all(memberships)

    print(
        f"Seeded {len(firms)} firms, {len(clients)} clients, "
        f"{len(users)} users, {len(matters)} matters, "
        f"and {len(memberships)} memberships."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Load the local workspace fixtures.")
    parser.add_argument("seed_file", type=Path)
    parser.add_argument("--password", help="Password for the five demo accounts (or set DEMO_PASSWORD).")
    args = parser.parse_args()

    password = args.password or os.environ.get("DEMO_PASSWORD") or getpass(
        "Password for the five local demo accounts: "
    )
    if not password.strip():
        parser.error("Enter a password.")

    seed_database(args.seed_file, password)


if __name__ == "__main__":
    main()

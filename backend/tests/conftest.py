"""Test setup: a separate PostgreSQL database, reset to the starting demo state per test.

The test database is DATABASE_URL from backend/.env with `_test` appended to the database
name (override with TEST_DATABASE_URL). Create it once, for example:

    psql -U postgres -c "CREATE DATABASE legal_workspace_test OWNER workspace_user"
"""

import os
from pathlib import Path

from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]


def _test_database_url() -> str:
    if os.environ.get("TEST_DATABASE_URL"):
        return os.environ["TEST_DATABASE_URL"]
    base = os.environ.get("DATABASE_URL")
    if not base:
        for line in (BACKEND / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                base = line.split("=", 1)[1].strip().strip('"').strip("'")
    url = make_url(base)
    return url.set(database=f"{url.database}_test").render_as_string(hide_password=False)


# Must happen before `app` is imported: settings read DATABASE_URL at import time.
os.environ["DATABASE_URL"] = _test_database_url()
if not make_url(os.environ["DATABASE_URL"]).database.endswith("_test"):
    raise RuntimeError("Tests only run against a database whose name ends with _test.")

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Branch, Document, Matter, User  # noqa: E402
from scripts.reset import SAMPLE_DATA, reset_database  # noqa: E402
from scripts.seed import DEFAULT_DEMO_PASSWORD  # noqa: E402

EMAILS = {
    "maya": "maya@mehtarao.example",
    "arjun": "arjun@mehtarao.example",
    "nisha": "nisha@mehtarao.example",
    "kabir": "kabir@reviewer.example",
    "leena": "leena@iyermenon.example",
}


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(config, "head")


@pytest.fixture(autouse=True)
def fresh_state(migrated_database):
    reset_database(DEFAULT_DEMO_PASSWORD)


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def login():
    clients = []

    def make(name: str) -> TestClient:
        client = TestClient(app, headers={"Origin": settings.frontend_origin})
        response = client.post("/auth/login", json={"email": EMAILS[name], "password": DEFAULT_DEMO_PASSWORD})
        assert response.status_code == 200, response.text
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.close()


class Ids:
    """Look up runtime IDs for the supplied labels (they are not hardcoded)."""

    def __init__(self, session):
        self.session = session

    def matter(self, code: str) -> int:
        return self.session.scalar(select(Matter.id).where(Matter.code == code))

    def document(self, source_key: str) -> int:
        return self.session.scalar(select(Document.id).where(Document.source_key == source_key))

    def user(self, name: str) -> int:
        return self.session.scalar(select(User.id).where(User.email == EMAILS[name]))

    def main_branch(self, source_key: str) -> str:
        return str(self.session.scalar(select(Branch.id).join(Document, Document.id == Branch.document_id)
                                       .where(Document.source_key == source_key, Branch.name == "main")))


@pytest.fixture
def ids(db):
    return Ids(db)


@pytest.fixture
def sample_file():
    return lambda name: SAMPLE_DATA / "sources" / name

"""Shared test setup.

Tests use TEST_DATABASE_URL when supplied (the database must already exist).
Otherwise a separate local database ending in "_test" is created. A safety
check rejects the main database and names without the "_test" suffix before
any destructive statement. Every test starts with empty test tables.
"""

import os

# Must be set before the app is imported: fast password hashing in tests.
os.environ.setdefault("BCRYPT_ROUNDS", "4")
os.environ.setdefault("SECRET_KEY", "socialradar-tests-only-key-never-use-in-production")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  (registers the tables)
from app.config import DATABASE_URL
from app.database import Base, get_db
from app.main import app

_main_url = make_url(DATABASE_URL)


def checked_test_url(main_url, explicit_url: str | None = None):
    """Refuse ambiguous or production destinations before dropping any table."""
    if not main_url.database:
        raise pytest.UsageError("DATABASE_URL must include a database name")
    test_url = (
        make_url(explicit_url)
        if explicit_url
        else main_url.set(database=f"{main_url.database[:58]}_test")
    )
    if test_url.get_backend_name() != "postgresql":
        raise pytest.UsageError("Tests require a PostgreSQL test database")
    if (
        not test_url.database
        or not test_url.database.endswith("_test")
        or len(test_url.database.encode("utf-8")) > 63
        or test_url.database == main_url.database
    ):
        raise pytest.UsageError(
            "The test database must differ from DATABASE_URL, end in '_test', and fit 63 bytes"
        )
    return test_url


TEST_URL = checked_test_url(_main_url, os.getenv("TEST_DATABASE_URL"))
TEST_DB_NAME = TEST_URL.database


def _ensure_test_database() -> None:
    if os.getenv("TEST_DATABASE_URL"):
        # Managed hosting often disallows CREATE DATABASE. Use an explicitly
        # provisioned, disposable test database instead.
        return
    admin = create_engine(_main_url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            exists = conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DB_NAME}
            )
            if not exists:
                name = admin.dialect.identifier_preparer.quote_identifier(TEST_DB_NAME)
                conn.execute(text(f"CREATE DATABASE {name}"))
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def test_engine():
    _ensure_test_database()
    engine = create_engine(TEST_URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_database(test_engine):
    """Empty every table (and restart the ids) before each test."""
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with test_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
def test_session(test_engine):
    """Use the test database inside the app and give tests a session factory."""
    TestSession = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestSession
    app.dependency_overrides.clear()


PASSWORD = "password123"


@pytest.fixture
def anon_client(test_session) -> TestClient:
    """A client that is not logged in."""
    return TestClient(app)


@pytest.fixture
def make_client(test_session):
    """Factory: make_client("alice") registers alice, logs her in and returns a
    client that sends her token with every request."""

    def factory(name: str) -> TestClient:
        c = TestClient(app)
        data = {"email": f"{name}@example.com", "username": name, "password": PASSWORD}
        assert c.post("/auth/register", json=data).status_code == 201
        login = c.post("/auth/login", data={"username": name, "password": PASSWORD})
        assert login.status_code == 200, login.text
        c.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        return c

    return factory


@pytest.fixture
def client(make_client) -> TestClient:
    """A logged-in regular user (most tests use this one)."""
    return make_client("user1")


@pytest.fixture
def admin_client(make_client, test_session) -> TestClient:
    """A logged-in admin."""
    c = make_client("admin")
    with test_session() as db:
        db.execute(text("UPDATE users SET role = 'admin' WHERE username = 'admin'"))
        db.commit()
    return c


# --- helpers used by several test files ------------------------------------


def tracker_payload(**overrides) -> dict:
    payload = {
        "name": "Website Leads",
        "keywords": ["нужен сайт", "ищу разработчика", "website developer"],
        "excluded_keywords": ["бесплатно", "стажировка"],
        "platforms": ["bluesky", "threads"],
        "is_active": True,
    }
    payload.update(overrides)
    return payload


def post_payload(**overrides) -> dict:
    payload = {
        "platform": "bluesky",
        "external_id": "post-001",
        "author": "anna.bsky.social",
        "text": "Всем привет! Мне НУЖЕН САЙТ для магазина",
        "url": "https://bsky.app/profile/anna.bsky.social/post/post-001",
    }
    payload.update(overrides)
    return payload


def create_tracker(client: TestClient, **overrides) -> dict:
    response = client.post("/api/trackers", json=tracker_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def create_post(client: TestClient, **overrides) -> dict:
    response = client.post("/api/posts", json=post_payload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()

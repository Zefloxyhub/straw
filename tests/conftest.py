from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from straw.config import Settings
from straw.main import create_app

ADMIN_TOKEN = "test-admin-token"


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        secret_key=Fernet.generate_key().decode(),
        admin_token=ADMIN_TOKEN,
        max_upload_bytes=64 * 1024,
    )


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def mock_verifier():
    from straw.verifier import MockVerifier

    return MockVerifier(good_password="correct-password")


@pytest.fixture
def client(app, mock_verifier) -> TestClient:
    app.state.make_verifier = lambda: mock_verifier
    c = TestClient(app)
    c.headers["X-Admin-Token"] = ADMIN_TOKEN
    return c


@pytest.fixture
def anon_client(app) -> TestClient:
    return TestClient(app)


def make_csv(n: int, header: str | None = "email,password", start: int = 1) -> bytes:
    lines = [header] if header else []
    lines += [f"user{i}@gmail.com,Pass{i}!" for i in range(start, start + n)]
    return ("\n".join(lines) + "\n").encode()

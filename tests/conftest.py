from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from bicopilot.api import create_app
from bicopilot.config import Settings
from bicopilot.service import Copilot


@pytest.fixture(scope="session")
def settings(tmp_path_factory) -> Settings:
    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path_factory.mktemp('db') / 'warehouse.db'}"
    return Settings(
        database_url=url,
        llm_provider="fake",
        embedding_provider="hash",
        vector_backend="pgvector" if url.startswith("postgresql") else "memory",
        cache_url=os.environ.get("TEST_CACHE_URL", "memory"),
        as_of_date="2018-08-31",
        admin_token="test-admin-token",
    )


@pytest.fixture(scope="session")
def copilot(settings) -> Copilot:
    return Copilot(settings)


class Fictitious:
    """Made-up configuration for the disclosure checks. None of it exists: the hosts are under .internal, the
    credentials are words, the account ids are the word EXAMPLE. The checks sit inside existing tests, because
    the size of the suite is quoted in the README."""

    password = "not-a-real-password"
    cache_password = "another-fake-secret"
    api_key = "sk-proj-0123456789abcdefEXAMPLE"
    token = "abcdef0123456789EXAMPLE"
    database_url = f"postgresql://bi_owner:{password}@db-example.internal:5432/warehouse"
    cache_url = f"redis://cache_user:{cache_password}@cache-example.internal:6379"
    host, cache_host, user, address = "db-example.internal", "cache-example.internal", "bi_owner", "10.0.12.7"
    account, project = "org-EXAMPLE0123456789", "proj_EXAMPLE0123456789"
    credentials = (password, cache_password, api_key, token)
    identifiers = (database_url, cache_url, host, cache_host, user, address, account, project)
    # What a provider says when it limits an account, and what a driver says when it cannot log in.
    provider_message = (
        f"Error code: 429 - {{'error': {{'message': 'Rate limit reached for gpt-example in organization {account} "
        f"on project {project}. Incorrect API key provided: {api_key}. Sent Authorization: Bearer {token}'}}}}"
    )
    database_message = (
        f'connection to server at "{host}" ({address}), port 5432 failed: FATAL:  password authentication failed '
        f'for user "{user}"; tried {database_url} and {cache_url}'
    )

    def found(self, text: str, values: tuple[str, ...] | None = None) -> list[str]:
        """Which of the made-up values a text repeats: all of them, or only the ones given."""
        return [v for v in (values or self.credentials + self.identifiers) if v in text]

    def settings(self, base: Settings) -> Settings:
        """Settings that hold the made-up values, as a deployment's would hold real ones."""
        return base.model_copy(
            update={"database_url": self.database_url, "cache_url": self.cache_url, "llm_api_key": self.api_key}
        )


@pytest.fixture(scope="session")
def fictitious() -> Fictitious:
    return Fictitious()


@pytest.fixture
def open_client(settings, copilot):
    """A separate app on the session's copilot, with no visitor limits, for checks that ask several questions:
    the shared client's per-minute allowance stays with the tests that were already using it."""
    unlimited = settings.model_copy(update={"visitor_per_minute": 0, "visitor_daily_limit": 0, "global_daily_limit": 0})
    with TestClient(create_app(unlimited, copilot=copilot)) as c:
        yield c


@pytest.fixture(scope="session")
def client(settings, copilot) -> TestClient:
    app = create_app(settings, copilot=copilot)
    with TestClient(app) as c:
        yield c

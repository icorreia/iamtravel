"""Shared test setup.

Two things happen here, and the order matters:

1. At *import* time we scrub every real API key out of the environment and
   substitute obvious dummies. `agents/flight_agent.py` and
   `agents/season_agent.py` build their `create_agent(...)` instance at module
   import time, and `ChatGoogleGenerativeAI` refuses to construct without
   `GEMINI_API_KEY`/`GOOGLE_API_KEY`. conftest.py is imported before the test
   modules are collected, so setting the variables here is what makes
   `import agents.supervisor` work at all. Doing it in a fixture would be too
   late.

2. An autouse fixture re-applies the same scrubbing per test, so a test that
   mutates the environment cannot leak into the next one.

The scrubbing is also a safety net: no test should ever reach a real API with
the developer's real credentials, even if a request slips past its mock.
"""

import os

import pytest

# Keys the application reads. Values are deliberately non-functional.
DUMMY_ENV = {
    "GEMINI_API_KEY": "test-gemini-key",
    "OPENWEATHERMAP_API_KEY": "test-owm-key",
    "SERPER_DEV_API_KEY": "test-serper-dev-key",
    "SERP_API_KEY": "test-serpapi-key",
}

# `langchain-google-genai` reads GOOGLE_API_KEY before GEMINI_API_KEY. The
# project standardizes on GEMINI_API_KEY, so GOOGLE_API_KEY must be absent —
# otherwise a developer with it set locally would test a different code path.
UNSET_ENV = ["GOOGLE_API_KEY"]


def _apply_test_env() -> None:
    for name in UNSET_ENV:
        os.environ.pop(name, None)
    for name, value in DUMMY_ENV.items():
        os.environ[name] = value


_apply_test_env()


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch):
    """Give every test a clean, dummy-keyed environment."""
    for name in UNSET_ENV:
        monkeypatch.delenv(name, raising=False)
    for name, value in DUMMY_ENV.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


@pytest.fixture
def no_flight_api_keys(isolated_env):
    """Remove both flight backend keys, to exercise the fallback branch."""
    isolated_env.delenv("SERPER_DEV_API_KEY", raising=False)
    isolated_env.delenv("SERP_API_KEY", raising=False)


@pytest.fixture
def serpapi_only(isolated_env):
    """Leave only SERP_API_KEY set."""
    isolated_env.delenv("SERPER_DEV_API_KEY", raising=False)


@pytest.fixture
def serperdev_only(isolated_env):
    """Leave only SERPER_DEV_API_KEY set, to force the Serper.dev fallback."""
    isolated_env.delenv("SERP_API_KEY", raising=False)

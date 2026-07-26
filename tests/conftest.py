"""Shared test setup.

Every real API key is scrubbed from the environment and replaced with an
obvious dummy, in two places:

1. `pytest_configure`, which pytest calls before it imports any test module.
   This exists purely as a safety net. `tests/test_main.py` imports `main`,
   which calls `load_dotenv()` at import — so without this, a developer's real
   `.env` would be loaded into the environment during collection.

2. An autouse fixture that re-applies the same scrubbing per test, so a test
   that mutates the environment cannot leak into the next one.

No test should ever reach a real API with real credentials, even if a request
slips past its mock.

Note that (1) is *not* load-bearing for imports: the sub-agents build their
model lazily via `get_agent()`, so `import iamengine.agents.supervisor` succeeds with no
key at all. `test_agents.py` asserts that directly.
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

# Variables that must be *absent*, not dummied.
#
# `langchain-google-genai` reads GOOGLE_API_KEY before GEMINI_API_KEY. The
# project standardizes on GEMINI_API_KEY, so GOOGLE_API_KEY must be absent —
# otherwise a developer with it set locally would test a different code path.
#
# The LANGSMITH_/LANGCHAIN_ pair disables tracing. LangChain traces every
# `@tool` and every agent invocation through its callback manager, so a
# developer with tracing enabled in their `.env` would otherwise ship a trace
# to LangSmith for each test that calls `.invoke(...)` — real network traffic
# out of the suite, and a real project polluted with test runs. A dummy API
# key would not help: the flag is what has to be off.
UNSET_ENV = [
    "GOOGLE_API_KEY",
    "LANGSMITH_TRACING",
    "LANGSMITH_API_KEY",
    "LANGSMITH_PROJECT",
    "LANGSMITH_ENDPOINT",
    # Deprecated aliases, still honoured by langsmith if present.
    "LANGCHAIN_TRACING_V2",
    "LANGCHAIN_API_KEY",
    "LANGCHAIN_PROJECT",
]


def pytest_configure(config):
    """Scrub real credentials before any test module is imported."""
    for name in UNSET_ENV:
        os.environ.pop(name, None)
    for name, value in DUMMY_ENV.items():
        os.environ[name] = value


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

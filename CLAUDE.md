# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

iAMTravel is a LangChain/LangGraph multi-agent CLI assistant that answers travel questions (flights, best season/weather to visit, currency exchange) using Google Gemini models.

## Setup

The project is managed with **uv**. `pyproject.toml` is the single source of truth for dependencies and tool
configuration; there are no `requirements*.txt` files, and `uv.lock` is committed so every machine resolves
identically.

```bash
uv sync                 # creates .venv, installs runtime + dev deps from uv.lock
uv run python main.py   # the REPL
```

**Never activate the venv and never call bare `pytest`/`ruff`/`python`** — prefix with `uv run`, which re-syncs
the environment before each command so it cannot drift from the lockfile. After changing a dependency in
`pyproject.toml`, run `uv lock` and commit the result, or CI's `uv sync --locked` fails.

`.python-version` pins Python 3.14, matching `requires-python` and ruff's `target-version`. `[tool.uv]
package = false` keeps this an application rather than a library: `iamengine` is imported from the repo root,
never installed, so no build backend ever runs. That is what the earlier "no `[project]` table" rule was
really protecting — with `agents/` and `tools/` at the root, a backend would have claimed both generic names
as distribution packages.

`serpapi` and the legacy `google-search-results` both install a top-level package named
`serpapi`, so if both land in the same site-packages one overwrites the other and `serpapi.Client` disappears —
`iamengine/tools/flightsearch/serpapi_search.py` then fails at call time with `AttributeError`, not at import. The project wants
`serpapi>=1.0`.

Copy `.env.example` to `.env` and fill in keys:
- `GEMINI_API_KEY` — Gemini models (https://aistudio.google.com/api-keys). `langchain-google-genai` reads `GOOGLE_API_KEY` first and falls back to `GEMINI_API_KEY`; this project standardizes on `GEMINI_API_KEY`, so don't reintroduce `GOOGLE_API_KEY`.
- `OPENWEATHERMAP_API_KEY` — weather lookups (https://home.openweathermap.org/api_keys)
- `SERPER_DEV_API_KEY` — Serper.dev search (currency + flights)
- `SERP_API_KEY` — SerpApi (flights, preferred backend)

## Running

```bash
python main.py
```

Starts an interactive REPL (`main.py:33`). Special inputs:
- `/exit` — quit
- `/default` — substitutes a canned sample question (`DEFAULT_QUESTION` in `main.py`)

## Observability (LangSmith)

Tracing is opt-in and requires no code: set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` and
LangChain's callback manager exports every supervisor turn, sub-agent invocation and leaf `@tool` call as a nested
trace. `LANGSMITH_PROJECT` names the bucket. `langsmith` is already a transitive dependency of `langchain`.

`main.py` puts the per-run `thread_id` in **both** `configurable` (which keys the supervisor's `InMemorySaver`) and
`metadata` (which is what LangSmith reads to group a REPL session into one thread). Keep both if you touch that config.

`tests/conftest.py` unsets `LANGSMITH_*` and the deprecated `LANGCHAIN_*` aliases in `UNSET_ENV`. This matters:
`tests/test_main.py` imports `main`, which calls `load_dotenv()`, so a developer with tracing on in their `.env` would
otherwise emit a real trace for every test that calls `.invoke(...)`. Dummying the API key is not enough — the flag is
what has to be off.

## Tests and linting

```bash
uv run pytest                 # suite (tests/), 113 tests, no network
uv run pytest --cov           # with coverage summary; gate is fail_under = 90
uv run ruff check .           # lint
uv run ruff format --check .  # formatting
```

Config for all three lives in `pyproject.toml`. `.gitlab-ci.yml` runs `lint` and `pytest` stages, both on the
`ghcr.io/astral-sh/uv:python3.14-bookworm-slim` image with `uv sync --locked` as their `before_script`.

`ruff format` does **not** sort or regroup imports — that is `ruff check`'s `I001`, which also enforces the
blank lines between import groups. An editor that reformats imports on save can therefore produce a file
`ruff format --check` accepts and `ruff check` rejects.

Things to know before adding tests:

- **`tests/conftest.py` scrubs real keys in `pytest_configure`, before any test module is imported.** This is a safety
  net, not a workaround: `tests/test_main.py` imports `main`, which calls `load_dotenv()`, so without it a developer's
  real `.env` would enter the environment during collection. It also unsets `GOOGLE_API_KEY`, which langchain would
  otherwise prefer over `GEMINI_API_KEY`. An autouse fixture re-applies the same scrubbing per test.
- **No test may hit a real API.** `requests`-based tools (`currency`, `weather`, `serperdev_search`) are mocked with
  `responses`; `serpapi_search` gets a stub client; the LLM is never called — agent tests use a `FakeAgent`.
- **Sub-agent tools are patched at the factory**, e.g. `monkeypatch.setattr(flight_agent, "get_agent", lambda: fake)`.
  If a test needs the real agent, call `get_agent.cache_clear()` afterwards so a stale instance is not reused.
- `@tool`-decorated functions are exercised through `.invoke({...})`, the way an agent calls them.
- Currency and flight search share one `SERPER_DEV_API_KEY` — they hit the same Serper.dev endpoint.
  `tests/test_currency.py` asserts both that the shared key is used and that the old `SERPER_API_KEY` name is not.

## Architecture: supervisor + sub-agent-as-tool

This is a hierarchical LangChain agent setup (`create_agent` from `langchain.agents`), not a single flat agent:

1. **Supervisor** (`iamengine/agents/supervisor.py`) — top-level agent (`gemini-3.5-flash`) that owns the conversation. Its system prompt instructs it to extract departure city, destination city, and currency from the user's message, confirm dates/currency before proceeding, then route to one of two tools. It holds the actual conversational memory via `InMemorySaver`, keyed by a `thread_id` generated per process run in `main.py`.
2. **Sub-agents exposed as tools** — `get_best_flights` (`iamengine/agents/flight_agent.py`) and `get_best_season` (`iamengine/agents/season_agent.py`) are themselves full `create_agent` instances (model `gemini-3.1-flash-lite`), each wrapped with `@tool` so the supervisor can call them like any other tool. Each sub-agent has its own system prompt and its own tool set, and is invoked as a one-shot `get_agent().invoke(...)` with no shared memory/checkpointer — the supervisor is the only place conversation state persists.

   **Each sub-agent is built lazily by an `@lru_cache(maxsize=1)`-decorated `get_agent()`, not assigned at module level.** LangChain's subagents guide shows the module-level form, but that makes `import agents.flight_agent` fail without `GEMINI_API_KEY` — `create_agent` resolves the model string eagerly and `ChatGoogleGenerativeAI` validates the key in its constructor. Keep the factory when adding a sub-agent, and keep the `lru_cache`: without it the agent is rebuilt on every tool call. `@tool` reads only the wrapped function's signature and docstring, so this never affects tool registration.
3. **Leaf tools** (`iamengine/tools/`) — plain `@tool`-decorated functions that hit external APIs:
   - `iamengine/tools/currency.py` — exchange rate via a Serper.dev Google search, scraping snippets from organic results. Never returns an empty string: "No exchange rate information available." when `SERPER_DEV_API_KEY` is unset (mirroring `flight_information_tool`), and "No exchange rate found for X to Y." when the search yields no usable snippets — a rejected key, a rate limit and a genuinely empty result set all scrape to "" otherwise, which an agent reads as a successful lookup that found nothing.
   - `iamengine/tools/weather.py` — current weather via OpenWeatherMap.
   - `iamengine/tools/time.py` — placeholder stub that always returns "It's 9am" (not a real implementation).
   - `iamengine/tools/flightsearch/search.py` — dispatches to one of two flight-search backends depending on which API key is set: `SERP_API_KEY` (`serpapi_search.py`, SerpApi's `google_flights` engine) takes priority over `SERPER_DEV_API_KEY` (`serperdev_search.py`, Serper.dev). If neither key is set, it returns a "no flight information available" string instead of erroring. **The order is deliberate**: `SERPER_DEV_API_KEY` is also what `currency_information_tool` needs, so checking it first would mean that enabling currency lookups silently moved flight search onto the Serper.dev backend.

When adding a new capability, the pattern is: write a leaf `@tool` function in `iamengine/tools/`, then either add it to an existing sub-agent's tool list or create a new sub-agent (agent + `@tool` wrapper) in `iamengine/agents/` and register it on the supervisor in `iamengine/agents/supervisor.py`.

Airport codes: `flight_information_tool` takes `departure_airport_code`/`arrival_airport_code` (3-letter IATA) alongside the city names, and both backends use them as `departure_id`/`arrival_id`. The conversion from city name to IATA code is done by the LLM — the supervisor prompt (`iamengine/agents/supervisor.py`) extracts the codes and passes them along in the request, and the flight sub-agent prompt (`iamengine/agents/flight_agent.py`) resolves them before calling the tool. There is no lookup table.

Dates and currency: `flight_information_tool` also takes `outbound_date`, `currency` and an optional `return_date`
(empty means one-way, which selects SerpApi's `type=2` instead of `type=1`). **The name `return_date` is deliberate:
it matches the `google_flights` parameter exactly, from the tool signature through to the wire.** It was once called
`inbound_date` internally, which is not a parameter the engine knows — it was accepted as an unknown key, left
`type=1` without its required return date, and SerpApi answered 400. Don't reintroduce a separate internal name.
Dates must be `YYYY-MM-DD`; the tool validates the format and returns an instructive error string instead of raising, so the agent can re-ask the user. As with the airport codes, the natural-language-to-`YYYY-MM-DD` conversion is done by the supervisor prompt, which has today's date injected into it.

# iAMTravel

A LangChain/LangGraph multi-agent CLI assistant that answers travel questions — flights, best season to visit, and currency exchange — using Google Gemini models.

Ask it something like *"Today is July 01, 2026. What is the best flight between Lisbon and Hong Kong in August?"* and a supervisor agent will work out what you're asking, confirm the missing details, and delegate to the right specialist agent.

## Installation

The project uses [uv](https://docs.astral.sh/uv/). Install it once
([instructions](https://docs.astral.sh/uv/getting-started/installation/)), then:

```bash
uv sync
```

That is the whole setup. `uv` reads `pyproject.toml`, fetches Python 3.14 if you do not have it
(`.python-version` pins it), creates `.venv`, and installs the exact versions recorded in `uv.lock`.

There is no environment to activate. Every command runs through `uv run`, which syncs the environment
first, so it cannot go stale:

```bash
uv run python main.py   # the REPL
uv run pytest           # the test suite
uv run ruff check .     # the linter
```

If you prefer an activated shell, `source .venv/bin/activate` after `uv sync` still works as usual.

> `pyproject.toml` is the single source of truth for dependencies — there are no `requirements*.txt` files.
> `uv.lock` is committed, so every machine and CI resolve to identical versions; run `uv lock` after changing
> a dependency. `[tool.uv] package = false` keeps the repo an application rather than an installable library:
> `iamengine` is imported from the repo root, never installed.

## Configuration

Copy `.env.example` to `.env` and fill in your keys:

```bash
cp .env.example .env
```

| Variable | Used for | Where to get it |
| --- | --- | --- |
| `GEMINI_API_KEY` | Gemini models (supervisor + sub-agents) | https://aistudio.google.com/api-keys |
| `OPENWEATHERMAP_API_KEY` | Weather lookups | https://home.openweathermap.org/api_keys |
| `SERPER_DEV_API_KEY` | Serper.dev search (currency exchange; flights fallback) | https://serper.dev/dashboard |
| `SERP_API_KEY` | SerpApi `google_flights` (flights, preferred backend) | https://serpapi.com/manage-api-key |

`GEMINI_API_KEY` is required. Note that `langchain-google-genai` also accepts `GOOGLE_API_KEY` and gives it precedence 
when both are set — if you have a stale `GOOGLE_API_KEY` exported in your shell, unset it or it will shadow 
`GEMINI_API_KEY`. Flight search needs at least one of `SERPER_DEV_API_KEY` or `SERP_API_KEY` — with neither set, 
the flight tool returns *"No flight information available."* rather than erroring.

## Usage

```bash
uv run python main.py
```

This starts an interactive prompt. Ask about flights, best travel season/weather, or currency exchange. Special commands:

- `/exit` — quit
- `/default` — run a canned sample question
- `Ctrl+C` — quit

Each process run generates a fresh `thread_id`, so conversation memory lasts for the lifetime of one session and is 
not persisted to disk.

## Architecture

iAMTravel uses a **hierarchical supervisor + sub-agent-as-tool** pattern, built on `create_agent` from 
`langchain.agents`. There are three layers: a supervisor that owns the conversation, sub-agents wrapped as tools, 
and leaf tools that call external APIs.

Module paths in the diagram below are relative to the `iamengine/` package; `main.py` sits at the repo root.

```
                        ┌──────────────────────┐
   user ───────────────▶│      main.py         │  REPL, thread_id per run
                        └──────────┬───────────┘
                                   │
                        ┌──────────▼───────────┐
                        │     Supervisor       │  gemini-3.5-flash
                        │  agents/supervisor   │  + InMemorySaver (memory)
                        └─────┬──────────┬─────┘
                              │          │
            ┌─────────────────┘          └─────────────────┐
            │                                              │
  ┌─────────▼──────────┐                        ┌──────────▼─────────┐
  │  get_best_flights  │                        │  get_best_season   │
  │ agents/flight_agent│  gemini-3.1-flash-lite │ agents/season_agent│
  └─────┬────────┬─────┘                        └─────┬─────────┬────┘
        │        │                                    │         │
  ┌─────▼────┐ ┌─▼──────────┐                  ┌──────▼───┐ ┌───▼──────┐
  │ currency │ │   search   │                  │ weather  │ │  time    │
  └────┬─────┘ └─────┬──────┘                  └────┬─────┘ └──────────┘
       │             │                              │        (stub)
   Serper.dev    Serper.dev / SerpApi        OpenWeatherMap
```

### 1. Supervisor — `iamengine/agents/supervisor.py`

The top-level agent (`gemini-3.5-flash`) owns the conversation. Its system prompt tells it to:

- extract the **departure city**, **destination city**, and **currency** from the user's message (defaulting the 
  currency to that of the departure city);
- convert each city to its main international **3-letter IATA airport code** (Lisbon → `LIS`, Hong Kong → `HKG`);
- convert the travel dates to **`YYYY-MM-DD`**, using today's date (injected into the prompt) to resolve relative 
  phrasing like *"next Friday"*;
- confirm dates and currency *before* kicking off any flight request;
- route to `get_best_flights` or `get_best_season`.

The supervisor is the **only** place conversation state lives. It holds an `InMemorySaver` checkpointer keyed by the 
`thread_id` that `main.py` generates per process run.

### 2. Sub-agents exposed as tools — `iamengine/agents/`

`get_best_flights` and `get_best_season` are themselves full `create_agent` instances (`gemini-3.1-flash-lite`), each 
wrapped with `@tool` so the supervisor can call them like any other tool. Each has its own system prompt and its own 
tool set, and is invoked one-shot via `get_agent().invoke(...)` with **no checkpointer** — sub-agents are stateless 
between calls.

**Sub-agents are constructed lazily.** LangChain's own [subagents 
guide](https://docs.langchain.com/oss/python/langchain/multi-agent/subagents) assigns the `create_agent(...)` result 
to a module-level variable, but that makes construction a side effect of import: `create_agent` resolves the model 
string immediately and `ChatGoogleGenerativeAI` validates the API key in its constructor, so `import 
iamengine.agents.flight_agent` raises without `GEMINI_API_KEY` set. This project instead wraps each one in a factory:

```python
@lru_cache(maxsize=1)
def get_agent():
    return create_agent(model="google_genai:gemini-3.1-flash-lite", ...)
```

`@lru_cache(maxsize=1)` matters: without it the agent would be rebuilt on every tool call, where the module-level form 
built it once. The cache keeps that build-once behaviour while deferring the work — and the key requirement — to first 
use.

This is deliberate deviation from the documented pattern, for testability. The modules can now be imported for 
introspection with no credentials at all, which is what lets the test suite collect without a key; `@tool` only ever 
reads the wrapped function's signature and docstring, so the tool objects the supervisor registers are unaffected. 
Laziness defers the key requirement rather than removing it — `get_agent()` still raises without one. Both properties 
are asserted in `tests/test_agents.py::TestLazyConstruction`.

| Sub-agent | Role | Tools |
| --- | --- | --- |
| `get_best_flights` | Cheapest / fastest / alliance-specific flights; always reports price, stops, and total flight time | `currency_information_tool`, `flight_information_tool` |
| `get_best_season` | Best time of year to visit, weather at the destination, high/low seasons | `get_weather`, `get_time` |

### 3. Leaf tools — `iamengine/tools/`

Plain `@tool`-decorated functions that hit external APIs:

| Tool | File | Backend |
| --- | --- | --- |
| `currency_information_tool` | `iamengine/tools/currency.py` | Serper.dev Google search, scraping snippets from organic results |
| `flight_information_tool` | `iamengine/tools/flightsearch/search.py` | Dispatches to a backend (see below) |
| `get_weather` | `iamengine/tools/weather.py` | OpenWeatherMap current weather |
| `get_time` | `iamengine/tools/time.py` | Stub — always returns "It's 9am" |

**Flight backend selection** (`iamengine/tools/flightsearch/search.py`) is by key precedence:

1. `SERP_API_KEY` set → `serpapi_search.py` (SerpApi `google_flights` engine)
2. else `SERPER_DEV_API_KEY` set → `serperdev_search.py` (Serper.dev search)
3. else → returns `"No flight information available."`

### Extending

To add a new capability:

1. Write a leaf `@tool` function in `iamengine/tools/`.
2. Either add it to an existing sub-agent's `tools=[...]` list, **or** create a new sub-agent (a `create_agent` 
3. instance plus a `@tool` wrapper) in `iamengine/agents/`.
3. If you created a new sub-agent, register it on the supervisor's `tools=[...]` in `iamengine/agents/supervisor.py` and mention 
4. the routing rule in the supervisor's system prompt.
5. Add tests under `tests/` — see below.

## Development

`uv sync` installs the `dev` dependency group (pytest, coverage, ruff) alongside the runtime
dependencies, so there is nothing extra to install.

### Tests

```bash
uv run pytest                                   # run the suite
uv run pytest --cov                             # with a coverage summary
uv run pytest --cov --cov-report=html           # browsable report in htmlcov/
uv run pytest tests/test_flights_tool.py -v     # a single module
```

No test reaches a real API. `tests/conftest.py` replaces every API key with a dummy at import time and re-applies it
per test, HTTP calls through `requests` are intercepted with [`responses`](https://github.com/getsentry/responses),
and the SerpApi client is stubbed. That import-time substitution is also what makes the suite runnable at all:
`iamengine/agents/flight_agent.py` and `iamengine/agents/season_agent.py` construct their model on import, which fails without a key.

The suite deliberately does **not** call an LLM. What it covers is the code this repo owns — argument normalization,
date validation, backend selection, response parsing, the REPL loop, and the agent wiring (which tools are registered,
what the prompts commit to, how a reply is unwrapped). Model behaviour is not asserted on.

Coverage is currently 100% of statements and branches; the pipeline gate (`fail_under`) sits at 90%.

### Linting

```bash
uv run ruff check .          # lint
uv run ruff check --fix .    # apply safe fixes
uv run ruff format .         # format
uv run ruff format --check . # verify formatting without writing
```

Note that `ruff format` does **not** sort or regroup imports — that is `ruff check`'s `I001`, which is
also what enforces the blank lines between import groups. The two commands catch different things, and
the pipeline runs both.

Configuration lives in `pyproject.toml`. `E501` (line length) is off because the agent system prompts are prose, and
`main.py` is exempt from `E402` because it must call `load_dotenv()` before importing the agents.

### CI

`.gitlab-ci.yml` runs `lint` (ruff check + format check, published as a GitLab Code Quality report) and `pytest`
(JUnit results plus a Cobertura coverage report) alongside the existing SAST and secret-detection jobs.

## Roadmap

Planned work, in dependency order. The rationale for the first four items is in
[claude-discussions/production-scale.md](claude-discussions/production-scale.md); each was chosen over a
named alternative rather than by default.

| # | Item | Status |
| --- | --- | --- |
| 1 | Async streaming agent invocation (`astream_events`), transport-agnostic | **Done** |
| 2 | FastAPI layer exposing the supervisor over SSE, on the in-process checkpointer | Planned |
| 3 | `AsyncPostgresSaver` in place of `InMemorySaver`; `thread_id` per conversation rather than per process | Planned |
| 4 | React + Vite + TypeScript SPA, served as static files by FastAPI | Planned |
| 5 | Single-agent benchmark harness | Planned |
| 6 | Caching, auth and rate limiting | Before any real traffic |

Step 1 is a prerequisite for everything after it: building a UI against a blocking supervisor would mean
building it twice.

Persistence (3) deliberately lands *after* the API (2) rather than before. Shipping the endpoint on the
existing `InMemorySaver` gives a streaming endpoint that can be verified with `curl` before a database is
in the picture, so a failure at that point is unambiguously in the streaming code. It also isolates one
supply risk: `psycopg[binary]` may not publish wheels for the pinned Python 3.14, and discovering that
first would block work that does not depend on it.

It must be `AsyncPostgresSaver`, not `PostgresSaver` — the synchronous saver inherits `aput`/`aget_tuple`
from the base class, where they raise `NotImplementedError`, so it would fail on the first token of the
first streamed request. `InMemorySaver` overrides all four async methods, which is why step 2 works
without it.

### Single-agent benchmark harness

The one item that measures rather than adds. Full design in
[claude-discussions/single-agent-benchmark.md](claude-discussions/single-agent-benchmark.md).

The supervisor + sub-agent-as-tool pattern is a **trade**, and this repo currently asserts nothing about
its price. A flat agent holding all four leaf tools answers a flight question in roughly half the model
round-trips, so the hierarchy is expected to cost *more* per query, on both tokens and latency. What it
buys is small single-purpose prompts, independently testable sub-agents, and a supervisor context that
never accumulates tool-level detail. The harness exists to put a number on that cost.

Three arms, because the current design changes two variables at once — topology **and** model tier:

| Arm | Topology | Models | Isolates |
| --- | --- | --- | --- |
| **A** | Flat agent, all four leaf tools | `gemini-3.5-flash` | Baseline |
| **B** | Supervisor → 2 sub-agents (current design) | `3.5-flash` + `3.1-flash-lite` | The shipped system |
| **C** | Supervisor → 2 sub-agents | `3.5-flash` throughout | Topology cost, tiering removed |

Comparing only A against B would credit the topology with a saving that tiering is probably responsible
for.

Design constraints, in short:

- **Upstream responses are replayed from committed cassettes**, reusing the `responses` / stub-client
  approach in `tests/conftest.py`. Both arms then see byte-identical tool output, upstream variance
  leaves the measurement, and repeat runs are free. The figure this yields is **LLM-path latency, not
  end-to-end latency** — real end-to-end time is dominated by the flight API.
- **Quality is scored alongside cost**, via a deterministic per-query rubric (correct IATA codes, dates
  echoed correctly, price in the requested currency, one-way handled as one-way). Without it the
  benchmark rewards whichever arm answers badly the fastest.
- **Tokens are split per model tier**, since that is where any real saving lives. `usage_metadata` is the
  in-process source; a LangSmith trace is the cross-check on tier attribution.
- **A fixed, committed query set**, including the underspecified and ambiguous cases where the
  supervisor's extra turns are supposed to earn their cost, with 3–5 repeats per query and medians
  reported rather than single runs.

It lives in `benchmarks/`, **not** `tests/`: it needs a real `GEMINI_API_KEY`, costs money, and takes
minutes — all three are things the test suite is deliberately built to avoid, and `tests/conftest.py`
scrubs the very key it requires. Results are committed as JSON plus a `RESULTS.md` write-up, so the
numbers are reviewable without re-running them.

```bash
uv run python -m benchmarks.run --arms A,B,C --repeats 5   # planned interface
```

## Known limitations

- **Airport codes are resolved by the LLM, not a lookup table.** The supervisor and flight agent convert city names 
     to 3-letter IATA codes from the model's own knowledge, so an ambiguous city (multiple airports) or an obscure one 
     can yield the wrong code. The prompts tell the agents to ask rather than guess, but that is a prompt-level 
     guarantee only.
- **`iamengine/tools/time.py` is a placeholder** — it always answers "It's 9am", regardless of the city.
- **`serperdev_search.py` prints the raw API response** to stdout, which is noisy during a REPL session.
- Conversation memory is in-process only; restarting `main.py` starts a fresh thread.

# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

iAMTravel is a LangChain/LangGraph multi-agent CLI assistant that answers travel questions (flights, best season/weather to visit, currency exchange) using Google Gemini models.

## Setup

There is no `requirements.txt` or `pyproject.toml` — dependencies are installed manually:

```bash
python3 -m venv .venv
source .venv/bin/activate

pip install langchain
pip install python-dotenv
pip install langchain-google-genai
pip install langchain-google-community
pip install pyowm
pip install langchain-openai
pip install serpapi
pip install -U langgraph
```

Copy `.env.example` to `.env` and fill in keys:
- `GOOGLE_API_KEY` — Gemini models (https://aistudio.google.com/api-keys)
- `OPENWEATHERMAP_API_KEY` — weather lookups (https://home.openweathermap.org/api_keys)
- `SERPER_DEV_API_KEY` — Serper.dev search (currency + flights)
- `SERP_API_KEY` — SerpApi (flights fallback)

## Running

```bash
python main.py
```

Starts an interactive REPL (`main.py:33`). Special inputs:
- `/exit` — quit
- `/default` — substitutes a canned sample question (`DEFAULT_QUESTION` in `main.py`)

There is currently no automated test suite or lint configuration in this repo.

## Architecture: supervisor + sub-agent-as-tool

This is a hierarchical LangChain agent setup (`create_agent` from `langchain.agents`), not a single flat agent:

1. **Supervisor** (`agents/supervisor.py`) — top-level agent (`gemini-3.5-flash`) that owns the conversation. Its system prompt instructs it to extract departure city, destination city, and currency from the user's message, confirm dates/currency before proceeding, then route to one of two tools. It holds the actual conversational memory via `InMemorySaver`, keyed by a `thread_id` generated per process run in `main.py`.
2. **Sub-agents exposed as tools** — `get_best_flights` (`agents/flight_agent.py`) and `get_best_season` (`agents/season_agent.py`) are themselves full `create_agent` instances (model `gemini-3.1-flash-lite`), each wrapped with `@tool` so the supervisor can call them like any other tool. Each sub-agent has its own system prompt and its own tool set, and is invoked as a one-shot `agent.invoke(...)` with no shared memory/checkpointer — the supervisor is the only place conversation state persists.
3. **Leaf tools** (`tools/`) — plain `@tool`-decorated functions that hit external APIs:
   - `tools/currency.py` — exchange rate via a Serper.dev Google search, scraping snippets from organic results.
   - `tools/weather.py` — current weather via OpenWeatherMap.
   - `tools/time.py` — placeholder stub that always returns "It's 9am" (not a real implementation).
   - `tools/flights/flights.py` — dispatches to one of two flight-search backends depending on which API key is set: `SERPER_DEV_API_KEY` (`serperdev_search.py`, Serper.dev) takes priority over `SERP_API_KEY` (`serpapi_search.py`, SerpApi's `google_flights` engine). If neither key is set, it returns a "no flight information available" string instead of erroring.

When adding a new capability, the pattern is: write a leaf `@tool` function in `tools/`, then either add it to an existing sub-agent's tool list or create a new sub-agent (agent + `@tool` wrapper) in `agents/` and register it on the supervisor in `agents/supervisor.py`.

Note: `tools/flights/serpapi_search.py` currently ignores its `current_country_code`/`current_city`/`destination` arguments and always queries a hardcoded `LIS`→`HKG` route with fixed dates — keep this in mind if debugging flight results that don't match the requested route.

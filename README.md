# iAMTravel

A LangChain/LangGraph multi-agent CLI assistant that answers travel questions — flights, best season to visit, and currency exchange — using Google Gemini models.

Ask it something like *"Today is July 01, 2026. What is the best flight between Lisbon and Hong Kong in August?"* and a supervisor agent will work out what you're asking, confirm the missing details, and delegate to the right specialist agent.

## Installation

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

> There is no `requirements.txt` or `pyproject.toml` — dependencies are installed manually.

## Configuration

Copy `.env.example` to `.env` and fill in your keys:

```bash
cp .env.example .env
```

| Variable | Used for | Where to get it |
| --- | --- | --- |
| `GEMINI_API_KEY` | Gemini models (supervisor + sub-agents) | https://aistudio.google.com/api-keys |
| `OPENWEATHERMAP_API_KEY` | Weather lookups | https://home.openweathermap.org/api_keys |
| `SERPER_DEV_API_KEY` | Serper.dev search (flights, preferred backend) | https://serper.dev/dashboard |
| `SERP_API_KEY` | SerpApi `google_flights` (flights fallback) | https://serpapi.com/manage-api-key |

`GEMINI_API_KEY` is required. Note that `langchain-google-genai` also accepts `GOOGLE_API_KEY` and gives it precedence 
when both are set — if you have a stale `GOOGLE_API_KEY` exported in your shell, unset it or it will shadow 
`GEMINI_API_KEY`. Flight search needs at least one of `SERPER_DEV_API_KEY` or `SERP_API_KEY` — with neither set, 
the flight tool returns *"No flight information available."* rather than erroring.

## Usage

```bash
python main.py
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
  │ currency │ │  flights   │                  │ weather  │ │  time    │
  └────┬─────┘ └─────┬──────┘                  └────┬─────┘ └──────────┘
       │             │                              │        (stub)
   Serper.dev    Serper.dev / SerpApi        OpenWeatherMap
```

### 1. Supervisor — `agents/supervisor.py`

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

### 2. Sub-agents exposed as tools — `agents/`

`get_best_flights` and `get_best_season` are themselves full `create_agent` instances (`gemini-3.1-flash-lite`), each 
wrapped with `@tool` so the supervisor can call them like any other tool. Each has its own system prompt and its own 
tool set, and is invoked one-shot via `agent.invoke(...)` with **no checkpointer** — sub-agents are stateless 
between calls.

| Sub-agent | Role | Tools |
| --- | --- | --- |
| `get_best_flights` | Cheapest / fastest / alliance-specific flights; always reports price, stops, and total flight time | `currency_information_tool`, `flight_information_tool` |
| `get_best_season` | Best time of year to visit, weather at the destination, high/low seasons | `get_weather`, `get_time` |

### 3. Leaf tools — `tools/`

Plain `@tool`-decorated functions that hit external APIs:

| Tool | File | Backend |
| --- | --- | --- |
| `currency_information_tool` | `tools/currency.py` | Serper.dev Google search, scraping snippets from organic results |
| `flight_information_tool` | `tools/flights/flights.py` | Dispatches to a backend (see below) |
| `get_weather` | `tools/weather.py` | OpenWeatherMap current weather |
| `get_time` | `tools/time.py` | Stub — always returns "It's 9am" |

**Flight backend selection** (`tools/flights/flights.py`) is by key precedence:

1. `SERPER_DEV_API_KEY` set → `serperdev_search.py` (Serper.dev search)
2. else `SERP_API_KEY` set → `serpapi_search.py` (SerpApi `google_flights` engine)
3. else → returns `"No flight information available."`

### Extending

To add a new capability:

1. Write a leaf `@tool` function in `tools/`.
2. Either add it to an existing sub-agent's `tools=[...]` list, **or** create a new sub-agent (a `create_agent` 
3. instance plus a `@tool` wrapper) in `agents/`.
3. If you created a new sub-agent, register it on the supervisor's `tools=[...]` in `agents/supervisor.py` and mention 
4. the routing rule in the supervisor's system prompt.

## Known limitations

- **Airport codes are resolved by the LLM, not a lookup table.** The supervisor and flight agent convert city names 
     to 3-letter IATA codes from the model's own knowledge, so an ambiguous city (multiple airports) or an obscure one 
     can yield the wrong code. The prompts tell the agents to ask rather than guess, but that is a prompt-level 
     guarantee only.
- **`tools/currency.py` reads `SERPER_API_KEY`**, but `.env.example` defines `SERPER_DEV_API_KEY`. Unless you also 
     set `SERPER_API_KEY`, currency lookups send an empty API key and return no snippets.
- **`tools/time.py` is a placeholder** — it always answers "It's 9am", regardless of the city.
- **`serperdev_search.py` prints the raw API response** to stdout, which is noisy during a REPL session.
- Conversation memory is in-process only; restarting `main.py` starts a fresh thread.
- There is no automated test suite or lint configuration in this repo.

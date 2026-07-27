# LangSmith: why it showed nothing, how it works, and what it cannot see

**Date:** 2026-07-26
**Related:** [production-scale.md](production-scale.md) notes that observability stops being a
debugging nicety at scale and becomes how you find out which agent path is burning the budget.

**Questions asked:** LangSmith showed zeroed metrics after two runs — what was happening? How does it
monitor everything without any change to the codebase? Could it be used without LangChain?

---

## The diagnosis

**`LANGSMITH_TRACING` was set to `false` in `.env`.**

Tracing is opt-in. With that flag off, LangChain never attaches the tracing callback, so nothing is
sent regardless of how valid the API key is. The two earlier runs were genuinely never reported.

Everything else was configured correctly: valid `lsv2...` key, `LANGSMITH_PROJECT=iamtravel-tracer`,
and an endpoint of `https://eu.api.smith.langchain.com`.

The `false` value came from `.env.example`, which ships it that way deliberately with a comment
explaining the opt-in. Copying the example and not flipping the flag is the expected failure.

### Verification after flipping it to `true`

| Check | Result |
| --- | --- |
| Auth against the EU endpoint | OK — project `iamtravel-tracer` visible |
| Test trace ingestion | runs landed and were queryable |
| Real REPL runs | full nested traces present |
| Does the test suite leak traces? | **No** — run count unchanged across 113 tests |

That last row matters. `.env` now has tracing genuinely enabled for the first time, which is exactly
the situation `tests/conftest.py` was written to defend against: it unsets `LANGSMITH_*` in
`pytest_configure` so that importing `main` (which calls `load_dotenv()`) cannot turn every test into
a billed trace. It had never been exercised until now. It works.

### Region gotcha

The endpoint is the **EU** region, so traces appear only at `eu.smith.langchain.com`. An EU key sent
to the default US endpoint fails with `401 Invalid token` — a message that sends you hunting for a key
problem that does not exist. Worth uncommenting `LANGSMITH_ENDPOINT` in `.env.example` with a note
that EU accounts must set it.

---

## How it monitors everything with no code change

### Everything in the call path is a `Runnable`

`create_agent`, the compiled LangGraph, `@tool` functions and `ChatGoogleGenerativeAI` are all
LangChain `Runnable`s. Every `Runnable` emits lifecycle events as it executes — `on_chain_start`,
`on_llm_start`, `on_tool_start` and matching `_end` / `_error` counterparts. That machinery always
runs; the only question is whether anything is listening.

### The env var decides whether anyone listens

From `langchain_core/tracers/context.py`, `_get_trace_callbacks()` is approximately:

```python
if _tracing_v2_is_enabled():  # reads LANGSMITH_TRACING
    tracer = LangChainTracer(project_name=...)  # reads LANGSMITH_PROJECT
    # ...appended to the callback manager if not already present
```

`LangChainTracer` is a callback handler that converts lifecycle events into LangSmith run objects and
posts them. With the flag off, that branch never executes, no handler is attached, and the events
fire into nothing.

### Why it nests correctly

Each handler invocation carries a parent run ID, propagated down through `RunnableConfig` and
contextvars as execution descends. That is what turns a flat event stream into a tree. Uploads are
batched on a background thread, so tracing does not block the request.

A real trace from a REPL run, reconstructed from the API:

```
|- LangGraph  [chain]
   |- model  [chain]
      |- ChatGoogleGenerativeAI  [llm]
   |- tools  [chain]
      |- get_best_flights  [tool]
         |- LangGraph  [chain]              <- the sub-agent is itself a full graph
            |- model  [chain]
               |- ChatGoogleGenerativeAI  [llm]
            |- tools  [chain]
               |- flight_information_tool  [tool]
            |- model  [chain]
               |- ChatGoogleGenerativeAI  [llm]
   |- model  [chain]
      |- ChatGoogleGenerativeAI  [llm]
```

### The boundary — what it does not see

- **`requests.get` inside `get_weather` is not its own span.** You get the tool span and its duration;
  the HTTP call is invisible inside it. Note the tree above has no node for the actual flight API
  call.
- **Future FastAPI endpoints will not appear** unless decorated with `@traceable`. FastAPI is not a
  `Runnable`, so nothing instruments it for free.
- **Anything written outside LangChain abstractions is invisible.** Instrumentation follows the
  abstraction, not the process.

### Load-order gotcha

Flipping `LANGSMITH_TRACING` mid-process does *not* take effect — the value is resolved once and not
re-read. The flag must be correct **before** the process starts.

This is precisely why `main.py:4` calls `load_dotenv()` before importing anything from `iamengine`,
and why `tests/conftest.py` scrubs the variables in `pytest_configure` rather than in a fixture. Both
are load-order defences against this behaviour.

---

## Producing an error trace

The cheapest deterministic way, no LLM cost:

```python
from iamengine.tools.weather import get_weather

get_weather.invoke({"city": "Xyzzyville-Not-A-Real-Place"})
```

OpenWeatherMap returns 404, `weather.py:14`'s `raise_for_status()` propagates it, and LangSmith
records the tool run with `error=YES` and the traceback.

End-to-end alternative: run the REPL and ask about the best season to visit a made-up city. The
season sub-agent calls `get_weather`, and the error propagates up through the sub-agent to the
supervisor, giving an errored trace with the whole nested chain intact — at the cost of a couple of
Gemini calls.

### The asymmetry underneath

Most failure paths deliberately return error *strings* rather than raising, so LangSmith records them
as **successful** runs:

| Failure | Behaviour | LangSmith sees |
| --- | --- | --- |
| SerpApi rejects the request | `serpapi_search.py:39` returns a message | success |
| No flights found | returns a message | success |
| `SERPER_DEV_API_KEY` unset | `currency.py:54` returns a message | success |
| Bad date format | dispatcher returns instructive text | success |
| **OpenWeatherMap 4xx/5xx** | **raises** | **error** |

The design is mostly right — an agent that can read "flight search failed, the key was rejected" and
tell the user beats one whose run tears down. But **the error count is not a health signal for this
app**: flight search could fail on every request and the Errors panel would still read zero.

To get a real failure rate without changing agent behaviour, keep returning the string *and* mark the
run — attach a tag or metadata on the failure path, then filter on it in LangSmith.

Worth noting separately: `get_weather` is the only tool without a guard. Every sibling catches and
explains; it raises. That inconsistency is an oversight rather than a decision, and the fact that it
is the app's only error generator is a side effect of it.

---

## Using LangSmith without LangChain

Possible, and less work than it sounds. The SDK's `@traceable` decorator does most of it:

```python
from langsmith import traceable


@traceable(run_type="llm")
def call_gemini(prompt): ...


@traceable(run_type="tool")
def search_flights(origin, dest, date): ...
```

Batching, the background upload thread, and parent/child nesting via contextvars all still work —
call one inside the other and it nests exactly like the tree above.

### What you would take on

- **Deciding what to instrument, every time.** The real cost. `flight_information_tool` appeared in
  that trace because it is a `@tool`. Without LangChain, a function is traced only if someone
  remembered the decorator — and the forgotten ones are the ones needed at 2am.
- **Populating LLM runs properly.** `run_type="llm"` is what unlocks token counts and cost tracking.
  LangChain's integrations report usage from each provider's response shape; hand-rolled, you extract
  `usage_metadata` per provider, and getting it wrong still records the run — just with no cost data,
  silently.
- **Naming and structure conventions.** LangChain gives a consistent `chain` / `llm` / `tool`
  vocabulary for free. Rolling your own, the discipline is yours.

### They compose

`@traceable` and LangChain tracing share the same tracer and the same trace tree. A `@traceable`
FastAPI endpoint wrapping a LangChain agent produces **one** trace with the endpoint as root and the
agent nested beneath.

That is the clean way to close the visibility gap above: the endpoint gets a span, request metadata
lands on it, and the agent tree hangs underneath. The same trick makes the raw `requests.get` inside
`get_weather` its own span without abandoning anything.

So the framing is not LangChain-or-nothing. LangChain buys **automatic, conventional** instrumentation
of the agent layer; `@traceable` covers everything outside it — which here is about to mean the web
layer.

**Aside:** LangSmith's ingestion API is documented HTTP, so "no LangChain" does not even require the
Python SDK — that is how the TypeScript SDK works. But hand-writing runs over HTTP means owning
batching, retries and the run schema yourself, for no benefit if you are in Python anyway.

# Taking iAMTravel to production at scale

**Date:** 2026-07-26
**Context:** Planning a FastAPI HTTP layer and a web UI on top of the existing CLI assistant.

**Question asked:** If this became a production website with a considerable number of users, what
would change? Would FastAPI no longer be an option?

---

## Verdict: keep FastAPI

FastAPI is not the thing that breaks. For an LLM application, nearly every request spends its life
*waiting* on Gemini and SerpApi rather than executing Python. That is I/O-bound work, which is exactly
what an async framework is built for.

Replacing FastAPI with Go or Node would also mean abandoning LangChain and LangGraph, which is the
actual product. The realistic "different approach" at scale is not a different web framework — it is
adding layers around the one already chosen.

What genuinely has to change are three things that are fine for a REPL and fatal for a service.

---

## 1. The blocking agent call is the real bottleneck

`iamengine/agents/supervisor.py:61` calls `agent.invoke(...)` synchronously.

Placed inside an `async def` endpoint, that blocks the event loop for the entire 10–30 second agent
run, and every other user's request stalls behind it. Declaring the endpoint `def` instead of
`async def` partially rescues this — FastAPI moves sync endpoints to a threadpool — but it caps
concurrency at the threadpool size and spends memory on threads that are only sleeping.

**Fix:** `await agent.ainvoke(...)` / `.astream_events(...)` throughout.

This is the highest-leverage change and should land **before** any UI work. It changes the shape of
the endpoint, so a frontend built against the blocking version has to be rewritten.

## 2. `InMemorySaver` blocks horizontal scaling outright

`iamengine/agents/supervisor.py:9` holds `memory = InMemorySaver()` — a module-level singleton in
process RAM.

The moment there are two workers or two containers, a user's follow-up question lands on an instance
that has never heard of their `thread_id`, and the agent answers as though the conversation never
happened. Every deploy also wipes every conversation.

**Fix:** `PostgresSaver` as a drop-in replacement. The point is not durability for its own sake — it
is that moving state out of the process makes the app *stateless*, which is the property that allows
scaling by adding instances behind a load balancer with no sticky sessions.

Related: `main.py` generates one `thread_id` per process run. The API version needs one per
conversation, returned to the client and sent back on each turn.

## 3. Cost and rate limits become the binding constraint

This is the part that tends to surprise. Each user turn costs one supervisor LLM call, one sub-agent
LLM call, plus SerpApi and OpenWeatherMap requests. SerpApi bills per search. The ceiling is the
Gemini quota and the SerpApi invoice long before it is Python throughput.

So most scaling work is about *avoiding* calls:

- **Caching.** A flight search for LIS→HKG on a given date is identical for every user who asks
  within a few hours; currency rates likewise. Redis in front of the leaf tools cuts external spend
  substantially. Nothing in `iamengine/tools/flightsearch/` or `iamengine/tools/currency.py` caches
  anything today.
- **Auth and per-user rate limits.** An unauthenticated LLM endpoint is someone else's free Gemini
  quota. This is a security requirement, not an optimisation.

---

## Deployment shape

FastAPI under uvicorn workers (or several containers) behind a load balancer; Postgres for
checkpoints; Redis for cache and rate limiting; the frontend's static bundle served from a CDN or by
FastAPI itself. `.gitlab-ci.yml` grows a build-and-push-image stage.

Two specifics worth knowing early:

- **Proxy idle timeouts.** SSE connections stay open for the whole agent run. Default nginx timeouts
  and Cloudflare's ~100s limit will cut long responses.
- **Observability stops being optional.** The LangSmith skeleton is already wired in (see the
  Observability section of `CLAUDE.md`); at scale it becomes how you find out which agent path is
  burning the budget.

---

## The one alternative worth considering

**LangGraph Platform** (LangGraph Server) productionises exactly this shape — persistence, streaming,
queuing and thread management for agent apps — instead of assembling it from Postgres, Redis and
hand-written SSE. The tradeoff is a managed dependency and less control.

Keeping `iamengine` as a plain importable core leaves the project well positioned either to adopt it
without restructuring, or to skip it.

> **Followed up in [langgraph-server-vs-manual.md](langgraph-server-vs-manual.md)**, which covers
> running it locally, its Elastic-2.0 licence, and why a learning repository should build the
> components by hand while still using LangGraph Studio for inspection.

---

## On the UI stack (adjacent context)

The production question arose while choosing a frontend. Summary of that decision:

- **React + Vite + TypeScript**, as a static SPA talking to FastAPI over HTTP. Not because React is
  technically superior to Svelte or Vue, but because the component ecosystem for streaming chat UIs
  is deepest there.
- **Skip Next.js.** It ships its own Node server and API routes; with FastAPI planned, that means two
  backends and a constant question of which one owns a given piece of logic. Its payoff is SSR and
  SEO, which a chat assistant behind a session does not need.
- **Node is a build-time dependency only.** `npm run build` emits static files that FastAPI serves
  with `StaticFiles`; production needs Python alone. (Next.js is the exception — it needs a live Node
  process in production.)
- **Gradio** remains a legitimate shortcut if the assistant, rather than the UI, is the point:
  streaming chat in ~20 lines, mounted into FastAPI via `gr.mount_gradio_app()`, no Node at all. The
  cost is Gradio's look and Gradio's limits.

---

## Suggested order of work

1. Async + streaming agent invocation (`ainvoke` / `astream_events`).
2. `PostgresSaver` in place of `InMemorySaver`; `thread_id` per conversation rather than per process.
3. FastAPI layer exposing the above as SSE.
4. Frontend.
5. Caching, auth and rate limiting before any real traffic.

Steps 1 and 2 are prerequisites for 3 and 4 — building the UI first means building it twice.

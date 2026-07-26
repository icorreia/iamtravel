# LangGraph Server locally, and whether a learning repo should use it

**Date:** 2026-07-26
**Follows on from:** [production-scale.md](production-scale.md), which raised LangGraph Platform as
the one alternative to assembling persistence, streaming and queuing by hand.

**Questions asked:** Can LangGraph Server be installed and run locally? If iAMTravel is a learning
repository, does it still make sense to use it rather than managing the components manually?

---

## Yes, it runs locally

Two modes:

```bash
uv add --dev "langgraph-cli[inmem]"   # goes in the dev dependency group
langgraph dev                          # in-process server, hot reload, no Docker
```

`langgraph dev` starts an in-memory server and connects to **LangGraph Studio** for graph
visualisation. For the full stack — Postgres, Redis, task queue — `langgraph up` runs it under Docker
locally.

### Package facts (verified against PyPI on 2026-07-26)

| Package | Version | Licence | Notes |
| --- | --- | --- | --- |
| `langgraph-cli` | 0.4.31 | — | Provides `langgraph dev` / `langgraph up`; `[inmem]` extra for local |
| `langgraph-api` | 0.11.1 | **Elastic-2.0** | The server itself — source-available, *not* OSI open source |
| `langgraph-checkpoint-postgres` | 3.1.0 | permissive | Postgres checkpointer, **independent of the server** |

**On the licence:** Elastic License 2.0 is fine for a learning repository or self-hosted personal
use. The restrictions bite only if the software is offered to third parties as a managed service.
Expect the server to want a LangSmith API key — the project is already set up for that, see the
Observability section of `CLAUDE.md`.

**The important structural point:** `langgraph-checkpoint-postgres` is a separate, permissively
licensed package. Postgres-backed persistence is available *without* adopting the server. Those two
decisions are independent.

---

## Recommendation for a learning repository: do not build on it

The value proposition of LangGraph Server is that it handles persistence, streaming, background runs
and thread management on your behalf. In a learning repository, those are precisely the things worth
learning. Adopting the server means the interesting problems get solved behind a `langgraph.json`,
and what gets practised instead is configuring someone else's platform.

The manual path is also smaller than it sounds:

- **Postgres checkpointer** — close to a drop-in swap for `InMemorySaver`. An afternoon, not a
  project.
- **SSE streaming from FastAPI** — roughly thirty lines around `astream_events()`.
- **Thread management** — generating a conversation ID and passing it back and forth, which `main.py`
  already does on a per-process basis.

The skills also transfer. Understanding why a synchronous call starves an event loop, or why moving
state out of the process is what enables horizontal scaling, applies to every service built
afterwards. Configuring a managed platform does not carry across in the same way.

---

## The part worth using anyway: Studio

Run `langgraph dev` for **LangGraph Studio**, as an inspection tool rather than a deployment target.

Visualising a supervisor that routes into two sub-agents, each with its own tool set, is clarifying
in a way that reading `create_agent` calls is not — a request can be watched traversing the graph,
showing which branch fired and what the state was at each node.

This is low-friction in this repository specifically: `get_supervisor()` already returns a compiled
graph, so `langgraph.json` only has to point at it. No architectural change and no commitment — if it
proves unhelpful, delete one config file and one dev dependency.

---

## Conclusion

Build and deploy the components manually; keep Studio alongside as an inspection tool. That gets the
learning value and the visualisation without the lock-in or the licence question.

Revisit if the project ever stops being a learning exercise and the operational burden of
hand-rolled persistence, streaming and queuing starts to outweigh the understanding gained from
owning it.

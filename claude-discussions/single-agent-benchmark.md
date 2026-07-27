# Benchmarking the supervisor against a single-agent baseline

**Date:** 2026-07-27
**Context:** Arising from a review of how this project is described externally. The description claimed
the hierarchy was *cheaper and faster* than a flat agent. Nothing in the repo measures that, and the
claim is probably backwards — which is a good reason to actually measure it.

**Questions asked:** Is the supervisor + sub-agent-as-tool architecture faster and cheaper per query
than one flat agent holding every tool? How would we know?

---

## Verdict: measure it, but do not expect the hierarchy to win

State the hypothesis before collecting data, so the result is not retrofitted to whatever comes out.

**The hierarchy almost certainly costs more, on both axes.** A flat agent answers a flight question in
one model turn that emits a tool call, plus one to summarise the result. The supervisor spends a turn
deciding to call `get_best_flights`, the sub-agent spends a turn deciding to call
`flight_information_tool`, the sub-agent spends another turn writing prose from the result, and the
supervisor spends a final turn relaying it. That is roughly twice the model round-trips, and the
sub-agent's system prompt is re-sent on each of its turns.

What the hierarchy buys is not throughput:

- each prompt stays small and single-purpose, instead of one prompt that has to describe flights,
  weather, currency and dates at once;
- sub-agents are independently testable and independently swappable;
- a sub-agent's internal reasoning never enters the supervisor's context window, so the conversation
  does not accumulate tool-level detail across turns.

The interesting number is therefore **how much the hierarchy costs**, not whether it saves. A result
of "38% more tokens for prompts we can actually maintain" is a defensible engineering trade. A claim
of "40% cheaper" would be neither true nor believable to anyone who has built one of these.

---

## The confound that has to be designed out first

The current architecture changes **two** variables at once relative to a flat agent:

1. the topology (supervisor delegating vs. one agent), and
2. the model tier (`gemini-3.5-flash` supervisor, `gemini-3.1-flash-lite` sub-agents).

Comparing today's system against a flat `gemini-3.5-flash` agent measures the two together and
attributes the total to topology. That is the mistake to avoid, because tiering is very likely the
part that pays: pushing tool-calling turns onto the cheaper model is where any real cost saving in
this design comes from.

So the benchmark needs three arms, not two:

| Arm | Topology | Models | Isolates |
| --- | --- | --- | --- |
| **A** | Flat agent, all four leaf tools | `gemini-3.5-flash` | Baseline |
| **B** | Supervisor → 2 sub-agents (current design) | `3.5-flash` + `3.1-flash-lite` | The shipped system |
| **C** | Supervisor → 2 sub-agents | `3.5-flash` throughout | Topology cost, tiering removed |

B vs. C isolates the saving from tiering. C vs. A isolates the cost of the topology itself. A vs. B is
the headline comparison, and is only interpretable once the other two exist.

Arm A needs a merged system prompt — the union of the supervisor's extraction rules and both
sub-agents' tool-calling rules — and `tools=[currency_information_tool, flight_information_tool,
get_weather, get_time]`. Writing that prompt is itself informative: it is the artefact the hierarchy
exists to avoid.

---

## Isolating the LLM path from upstream API noise

SerpApi, Serper.dev and OpenWeatherMap contribute latency that has nothing to do with the
architecture, and their variance is larger than the effect being measured. A single slow SerpApi
response would swamp a 20% difference in model latency.

**Both arms must see byte-identical tool outputs, served locally.** Record each distinct tool call's
real response once, commit the recordings, and replay them during the run. This does three things:

- removes upstream latency and variance from the measurement;
- guarantees the arms are compared on the same information, so a quality difference is attributable
  to the agent and not to one arm getting a better flight list;
- makes repeated runs free, which is what allows enough repeats to say anything about variance.

The suite already has the machinery for this pattern — `responses` for the `requests`-based tools and
a stub client for SerpApi (see `tests/conftest.py`). The benchmark harness should reuse it rather than
invent a second mocking layer.

**The consequence has to be stated in the results:** what gets measured is *LLM-path latency*, not
end-user latency. Real end-to-end latency is dominated by the flight API. Reporting the replayed
number as an end-to-end figure would be a second false claim replacing the first one.

---

## Metrics

Per query, per arm:

| Metric | Source | Why |
| --- | --- | --- |
| Model round-trips | Count of `on_chat_model_end` events | The mechanism behind everything else; explains the cost result |
| Input / output tokens, per model | `usage_metadata` on each `AIMessage` | Must be split per tier, or the tiering effect is invisible |
| Cost | Tokens × published per-tier price at run date | Record the prices used in the results file; they change |
| Wall-clock latency | Monotonic clock around the invocation | With tools replayed, this is model + orchestration time |
| Answer quality | Rubric, scored per query | Non-negotiable — see below |
| Tool-call validity | Assertions on recorded call args | Did it pass a real IATA code, a `YYYY-MM-DD` date, the requested currency |

**Quality is not optional.** Latency and cost without a correctness axis will reward the arm that
answers badly the fastest — and a flat agent juggling one overloaded prompt is exactly where dropped
constraints (wrong airport, invented date, prices in the wrong currency) would show up. If quality is
not measured, the benchmark cannot distinguish "cheaper" from "worse".

Keep scoring cheap and legible: a per-query checklist of facts the answer must contain (both airport
codes correct, dates echoed correctly, price present in the requested currency, one-way handled as
one-way), scored 0/1 each. A deterministic rubric over a fixed query set is more defensible here than
an LLM judge, and it does not add a model to the thing being measured.

`usage_metadata` is the primary token source because it comes back in-process and needs no external
service. LangSmith is the cross-check: with `LANGSMITH_TRACING=true` the same run produces a trace
tree with per-span token counts and timings, which is the right way to confirm the harness is
attributing tokens to the correct tier. If the two disagree, the harness is wrong.

---

## Query set

Fixed, committed, and version-controlled alongside the results — a benchmark whose inputs drift
measures nothing. Roughly 25 queries, deliberately including the cases where the supervisor's
extra turns are supposed to earn their cost:

- **Round-trip flights**, fully specified (cities, dates, currency all present).
- **One-way flights** — exercises the `return_date` empty / `type=2` path.
- **Best-season / weather** questions, routing to the other sub-agent.
- **Currency-only** questions.
- **Multi-intent** — flights *and* best season in one message, which is where a flat agent's single
  prompt has the most to keep straight.
- **Underspecified** — missing currency or missing dates, where the correct behaviour is to *ask*,
  not to guess. The supervisor prompt commits to this explicitly; whether the flat agent holds the
  same line under a merged prompt is one of the more interesting things the benchmark will show.
- **Ambiguous city** (multiple international airports), where the prompts commit to asking rather
  than guessing.
- **Out of scope** — something the system has no tool for, checking it declines rather than
  hallucinating.

Multi-turn queries need a `thread_id` per arm per query so the checkpointer behaves as it does in the
REPL.

## Handling non-determinism

Temperature 0 where the model supports it, and **repeat each query 3–5 times per arm**. Report the
median and the spread, never a single run. Token counts are fairly stable; latency is not, and a
single-run latency difference is indistinguishable from noise.

Fail loudly rather than silently dropping a query: if an arm errors on a query, that is a result about
that arm, and it belongs in the output.

---

## Shape of the deliverable

```
benchmarks/
  __init__.py
  queries.yaml        # the fixed query set + per-query rubric
  cassettes/          # recorded upstream responses, committed
  arms.py             # arm A (flat agent), arm C (untiered hierarchy); B is the real supervisor
  harness.py          # replay, invoke, collect usage_metadata + timings
  run.py              # CLI: uv run python -m benchmarks.run --arms A,B,C --repeats 5
  results/            # timestamped JSON, committed
  RESULTS.md          # the write-up: hypothesis, method, numbers, caveats
```

**This does not go in `tests/`.** It needs a real `GEMINI_API_KEY`, costs money, and takes minutes —
all three are things the existing suite is explicitly built to avoid, and `tests/conftest.py` scrubs
the key that the benchmark requires. It also cannot run in the GitLab pipeline as configured, which
holds no model credentials on purpose. It is a script that is run deliberately, and whose *output* is
committed so the numbers are reviewable without re-running them.

What *should* have a normal unit test is the harness itself — rubric scoring and token aggregation are
ordinary code, and they can be tested against a fake agent the same way `tests/test_agents.py` does.

## Order of work

1. `queries.yaml` and the rubric. Fixing the inputs first prevents tuning the query set to the answer.
2. Cassette recording, reusing the `responses` / stub-client approach from `tests/conftest.py`.
3. The harness: replay, invoke, collect. Unit-test the aggregation against a fake agent.
4. Arm A — the flat agent and its merged prompt.
5. Arm C — the untiered hierarchy. Cheap, since it is the real supervisor with one model string
   changed.
6. Run, cross-check the token attribution against a LangSmith trace, write `RESULTS.md`.

Steps 1–3 are the real work; the arms are small once the harness exists.

## What the write-up must not say

- Not "faster and cheaper" unless the numbers say so, which they probably will not.
- Not an end-to-end latency claim, because the upstream APIs are replayed.
- Not a cost claim without the token split per tier, since that is where any saving actually lives.
- Not a single-run number presented as a measurement.

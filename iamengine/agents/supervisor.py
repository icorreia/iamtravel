import json
from collections.abc import AsyncIterator
from datetime import date

from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, dynamic_prompt
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from iamengine.agents.flight_agent import get_best_flights
from iamengine.agents.season_agent import get_best_season

memory = InMemorySaver()

# Shown when the model returns a reply with no text at all, so the REPL always has
# something to print.
NO_REPLY_MESSAGE = "I did not get a usable answer for that. Could you rephrase the question?"

# Which UI panel a tool's output belongs to. Anything unlisted is "other": it still
# reaches the client, which is free to ignore it.
PANEL_KINDS = {
    "flight_information_tool": "flights",
    "get_weather": "weather",
}


def build_system_prompt(today: date | None = None) -> str:
    """The supervisor's system prompt, with today's date resolved at call time.

    Split out of `get_supervisor` so it can be rendered without building an agent
    (which needs an API key), and so the date is resolved per model call rather
    than frozen when the graph is compiled.
    """
    today = today or date.today()

    return f"""
            You are a team supervisor. Analyze the user request.

            Before calling any tools, extract the following information from the user's query:
                - What is the departing city.
                - What is the destination city.
                - The 3-letter IATA airport code of each of those cities, converting the city name the
                  user typed into the code of its main international airport
                  (e.g. Lisbon -> LIS, Hong Kong -> HKG, Paris -> CDG, New York -> JFK).
                  If the user already typed a 3-letter code, keep it. If a city has several airports,
                  pick the main international one. If you cannot determine the code with confidence,
                  ask the user which airport they mean rather than guessing.
                - What is the currency, as a 3-letter code (EUR, USD, GBP, ...). If no currency is specified after the initial attempt, default to the currency of the departure city.
                - What is the departure date and, for a round trip, the return date. Convert whatever the
                  user wrote ("next Friday", "14 August", "mid-August") into YYYY-MM-DD using today's date
                  below. If the year is not stated, assume the next occurrence of that date in the future.
                  If the trip is one-way, there is no return date.

            When routing to get_best_flights, always include in the request: both city names, their IATA
            codes, the departure date and return date as YYYY-MM-DD (or state that it is one-way), and the
            currency code.

            Ensure that the user has provided the currency and the target dates before starting any requests on flights.

            Context:
            Today is {today.isoformat()}

            Tools usage:
                - Route to get_best_flights for information regarding flights.
                - Route to get_best_season for information regarding the best time to visit the destination.
        """


@dynamic_prompt
def _todays_date_prompt(request: ModelRequest) -> str:
    """Re-render the system prompt before every model call.

    A server process outlives midnight. Interpolating the date when the graph is
    compiled would pin a long-lived supervisor to the date it booted on, so every
    request after that would resolve "next Friday" against a stale today. This
    middleware overrides `system_prompt=`, so `create_agent` is not given one.
    """
    return build_system_prompt()


def get_supervisor(checkpointer: BaseCheckpointSaver | None = None):
    """Compile a supervisor graph.

    Returns a new graph each call. `checkpointer` defaults to the module-level
    `memory`, which is what the CLI wants: every graph shares one in-process store
    keyed by thread_id. The web layer passes its own (Postgres-backed) saver so
    conversations survive a restart and are visible to every worker.
    """
    supervisor = create_agent(
        model="google_genai:gemini-3.5-flash",
        tools=[get_best_season, get_best_flights],
        middleware=[_todays_date_prompt],
        checkpointer=checkpointer or memory,
    )

    return supervisor


def invoke_supervisor(agent, config, question):
    """
    Main entry point for agent interactions with guide interception.
    """
    result = agent.invoke(input={"messages": [{"role": "user", "content": question}]}, config=config)

    # `.text` joins every text block and yields "" when there are none. Indexing
    # content_blocks[0] instead raises IndexError on a reply that carries no text,
    # and picks the wrong block whenever the model leads with a tool call or a
    # reasoning block rather than prose.
    response = result["messages"][-1].text

    return response or NO_REPLY_MESSAGE


def _tool_text(output) -> str:
    """The tool's result as a string.

    A tool run under a ToolNode reports its output as a ToolMessage; the same tool
    invoked directly reports a bare value. Both shapes reach this stream.
    """
    return str(getattr(output, "content", output))


def _tool_payload(event: dict, nested: bool) -> dict:
    """Describe a finished tool call for the client.

    `json` is the opportunistic part: `flight_information_tool` happens to return
    `json.dumps(...)` of SerpApi's flight list, so a UI can render it as a table.
    The Serper.dev backend returns prose and weather returns a formatted string --
    those leave `json` null, and the client falls back to `text`.
    """
    text = _tool_text(event["data"].get("output"))

    try:
        parsed = json.loads(text)
    except ValueError, TypeError:
        parsed = None
    if not isinstance(parsed, list | dict):
        parsed = None

    name = event["name"]

    return {
        "id": event["run_id"],
        "name": name,
        "kind": PANEL_KINDS.get(name, "other"),
        "nested": nested,
        "args": event["data"].get("input"),
        "json": parsed,
        "text": text,
    }


async def astream_supervisor(agent, config, question) -> AsyncIterator[dict]:
    """Stream one supervisor turn as `{"event": ..., "data": ...}` chunks.

    Transport-agnostic on purpose: this knows nothing about SSE or HTTP, so it can
    be driven by a fake agent in tests.

    The sub-agents' own model tokens arrive on the same `on_chat_model_stream`
    channel as the supervisor's, so forwarding everything would splice a sub-agent's
    internal monologue into the user-facing transcript. A chunk is the sub-agent's
    if any of its `parent_ids` is a tool run we have seen start and not yet finish.
    """
    open_tool_runs: set[str] = set()
    parts: list[str] = []

    try:
        async for event in agent.astream_events(
            {"messages": [{"role": "user", "content": question}]},
            config=config,
        ):
            kind = event["event"]
            parents = set(event.get("parent_ids") or [])

            if kind == "on_tool_start":
                open_tool_runs.add(event["run_id"])
                yield {
                    "event": "tool_start",
                    "data": {"id": event["run_id"], "name": event["name"], "nested": bool(parents & open_tool_runs)},
                }

            elif kind == "on_tool_end":
                nested = bool(parents & open_tool_runs)
                open_tool_runs.discard(event["run_id"])
                yield {"event": "tool_end", "data": _tool_payload(event, nested)}

            elif kind == "on_chat_model_stream":
                if parents & open_tool_runs:
                    continue
                if text := event["data"]["chunk"].text:
                    parts.append(text)
                    yield {"event": "token", "data": {"text": text}}

    except Exception as exc:
        # Deliberately broad: a failure anywhere in the agent has to reach the client
        # as an error frame. Letting it propagate would tear the stream down mid-flight,
        # and the browser cannot tell that apart from a network drop.
        yield {"event": "error", "data": {"message": str(exc), "type": type(exc).__name__}}
        return

    # Mirrors invoke_supervisor: a turn that produced no text still says something.
    yield {"event": "done", "data": {"text": "".join(parts) or NO_REPLY_MESSAGE}}

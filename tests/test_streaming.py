"""Tests for `astream_supervisor` (`iamengine/agents/supervisor.py`).

This is the seam the web layer streams from, so it is tested on its own rather
than through HTTP. The agent is faked by replaying a canned `astream_events`
sequence, the same way `test_agents.py` fakes a compiled agent with `FakeAgent` --
no LLM, no network.

Event dicts here mirror the real langchain shape: a `run_id`, a `parent_ids`
lineage, and a `data` payload. The ids are real UUIDs because the sub-agent token
filter is written against `parent_ids`, and stubbing them with sentinels would
test nothing.
"""

import asyncio
import json
import uuid

import pytest
from langchain_core.messages import AIMessageChunk, ToolMessage

from iamengine.agents import supervisor

SAMPLE_FLIGHTS = [{"price": 620, "total_duration": 900, "flights": [{"airline": "TAP"}]}]


def drain(agen):
    """Collect an async generator into a list.

    Three lines instead of a pytest-asyncio dependency: the rest of the suite is
    synchronous, and adding the plugin would also mean declaring `asyncio_mode`
    under `--strict-config`.
    """

    async def _run():
        return [chunk async for chunk in agen]

    return asyncio.run(_run())


def run_id():
    return str(uuid.uuid4())


def token_event(text, parent_ids=()):
    return {
        "event": "on_chat_model_stream",
        "name": "ChatGoogleGenerativeAI",
        "run_id": run_id(),
        "parent_ids": list(parent_ids),
        "data": {"chunk": AIMessageChunk(content=text)},
    }


def tool_start_event(name, rid, parent_ids=()):
    return {
        "event": "on_tool_start",
        "name": name,
        "run_id": rid,
        "parent_ids": list(parent_ids),
        "data": {"input": {"question": "..."}},
    }


def tool_end_event(name, rid, output, parent_ids=(), args=None):
    return {
        "event": "on_tool_end",
        "name": name,
        "run_id": rid,
        "parent_ids": list(parent_ids),
        "data": {"input": args or {}, "output": output},
    }


class FakeStreamingAgent:
    """Replays a canned event sequence; records how it was called."""

    def __init__(self, events):
        self.events = events
        self.calls = []

    async def astream_events(self, input=None, config=None, **kwargs):  # shadows builtin, matching the real signature
        self.calls.append({"input": input, "config": config, "kwargs": kwargs})
        for event in self.events:
            yield event


def stream(events, config=None, question="Flights to Hong Kong?"):
    agent = FakeStreamingAgent(events)
    return agent, drain(supervisor.astream_supervisor(agent, config or {}, question))


def of_type(chunks, event):
    return [c["data"] for c in chunks if c["event"] == event]


class TestCallShape:
    def test_wraps_the_question_as_a_user_message(self):
        agent, _ = stream([])

        assert agent.calls[0]["input"] == {"messages": [{"role": "user", "content": "Flights to Hong Kong?"}]}

    def test_passes_the_thread_config_through_untouched(self):
        config = {"configurable": {"thread_id": "abc-123"}, "metadata": {"thread_id": "abc-123"}}
        agent, _ = stream([], config=config)

        assert agent.calls[0]["config"] is config


class TestIrrelevantEvents:
    def test_event_types_we_do_not_handle_are_ignored(self):
        """A real stream is mostly chain/llm lifecycle events. Only tool calls and
        model tokens mean anything to a client, and the rest must not leak."""
        noise = [
            {"event": "on_chain_start", "name": "LangGraph", "run_id": run_id(), "parent_ids": [], "data": {}},
            {"event": "on_llm_end", "name": "ChatGoogleGenerativeAI", "run_id": run_id(), "parent_ids": [], "data": {}},
        ]
        _, chunks = stream([*noise, token_event("hello"), *noise])

        assert [c["event"] for c in chunks] == ["token", "done"]


class TestTokens:
    def test_forwards_supervisor_tokens_in_order(self):
        _, chunks = stream([token_event("The best "), token_event("option is TAP.")])

        assert of_type(chunks, "token") == [{"text": "The best "}, {"text": "option is TAP."}]

    def test_empty_token_chunks_are_not_forwarded(self):
        """The model emits empty chunks around tool calls; they are not text."""
        _, chunks = stream([token_event(""), token_event("real")])

        assert of_type(chunks, "token") == [{"text": "real"}]

    def test_done_carries_the_assembled_text(self):
        _, chunks = stream([token_event("The best "), token_event("option is TAP.")])

        assert of_type(chunks, "done") == [{"text": "The best option is TAP."}]

    def test_a_turn_with_no_text_falls_back_to_the_no_reply_message(self):
        """Same contract the REPL has: never hand back an empty string."""
        _, chunks = stream([])

        assert of_type(chunks, "done") == [{"text": supervisor.NO_REPLY_MESSAGE}]


class TestSubAgentTokensAreFiltered:
    """A sub-agent's own model tokens arrive on the same channel as the
    supervisor's. Forwarding them would splice its internal monologue into the
    user-facing transcript."""

    def test_tokens_produced_inside_an_open_tool_run_are_dropped(self):
        outer = run_id()
        _, chunks = stream(
            [
                token_event("Looking that up. "),
                tool_start_event("get_best_flights", outer),
                token_event("I should call the flight tool", parent_ids=[outer]),
                tool_end_event("get_best_flights", outer, "Cheapest is 620 EUR."),
                token_event("The cheapest is 620 EUR."),
            ]
        )

        assert of_type(chunks, "token") == [{"text": "Looking that up. "}, {"text": "The cheapest is 620 EUR."}]

    def test_the_dropped_tokens_do_not_reach_the_final_text(self):
        outer = run_id()
        _, chunks = stream(
            [
                tool_start_event("get_best_flights", outer),
                token_event("internal monologue", parent_ids=[outer]),
                tool_end_event("get_best_flights", outer, "done"),
                token_event("Here you go."),
            ]
        )

        assert of_type(chunks, "done") == [{"text": "Here you go."}]

    def test_a_dropped_token_can_be_the_last_event(self):
        """A sub-agent can be the last thing to speak if the supervisor's own turn
        produced no text; the stream must still terminate cleanly."""
        outer = run_id()
        _, chunks = stream(
            [
                tool_start_event("get_best_flights", outer),
                token_event("trailing monologue", parent_ids=[outer]),
            ]
        )

        assert of_type(chunks, "token") == []
        assert of_type(chunks, "done") == [{"text": supervisor.NO_REPLY_MESSAGE}]

    def test_tokens_resume_once_the_tool_run_closes(self):
        outer = run_id()
        _, chunks = stream(
            [
                tool_start_event("get_best_flights", outer),
                tool_end_event("get_best_flights", outer, "done"),
                token_event("after", parent_ids=[outer]),
            ]
        )

        assert of_type(chunks, "token") == [{"text": "after"}]


class TestToolPayloads:
    def test_serpapi_flight_json_is_parsed_for_the_panel(self):
        rid = run_id()
        _, chunks = stream(
            [tool_end_event("flight_information_tool", rid, ToolMessage(json.dumps(SAMPLE_FLIGHTS), tool_call_id="1"))]
        )
        (payload,) = of_type(chunks, "tool_end")

        assert payload["kind"] == "flights"
        assert payload["json"] == SAMPLE_FLIGHTS

    def test_serperdev_prose_leaves_json_null_and_keeps_the_text(self):
        """The fallback backend scrapes search snippets; there is nothing to render."""
        prose = "Flights from LIS to HKG start at 600 EUR\n\nGet flight details from Google Flights: http://x"
        _, chunks = stream([tool_end_event("flight_information_tool", run_id(), prose)])
        (payload,) = of_type(chunks, "tool_end")

        assert payload["kind"] == "flights"
        assert payload["json"] is None
        assert payload["text"] == prose

    def test_weather_is_routed_to_its_own_panel(self):
        _, chunks = stream([tool_end_event("get_weather", run_id(), "clear sky, 24.3°C")])
        (payload,) = of_type(chunks, "tool_end")

        assert payload["kind"] == "weather"
        assert payload["json"] is None
        assert payload["text"] == "clear sky, 24.3°C"

    @pytest.mark.parametrize("name", ["currency_information_tool", "get_time", "get_best_flights"])
    def test_unmapped_tools_are_other(self, name):
        _, chunks = stream([tool_end_event(name, run_id(), "whatever")])

        assert of_type(chunks, "tool_end")[0]["kind"] == "other"

    @pytest.mark.parametrize(
        "output",
        [ToolMessage("[1, 2]", tool_call_id="1"), "[1, 2]"],
        ids=["ToolMessage", "bare str"],
    )
    def test_output_is_extracted_from_either_shape(self, output):
        """Under a ToolNode the output is a ToolMessage; invoked directly it is bare."""
        _, chunks = stream([tool_end_event("flight_information_tool", run_id(), output)])

        assert of_type(chunks, "tool_end")[0]["json"] == [1, 2]

    def test_a_bare_json_scalar_is_not_treated_as_a_panel_payload(self):
        """`json.loads("620")` succeeds but there is nothing to render."""
        _, chunks = stream([tool_end_event("flight_information_tool", run_id(), "620")])

        assert of_type(chunks, "tool_end")[0]["json"] is None

    def test_tool_args_are_forwarded_so_the_panel_can_label_itself(self):
        args = {"departure_airport_code": "LIS", "arrival_airport_code": "HKG", "currency": "EUR"}
        _, chunks = stream([tool_end_event("flight_information_tool", run_id(), "[]", args=args)])

        assert of_type(chunks, "tool_end")[0]["args"] == args


class TestNesting:
    def test_a_leaf_tool_inside_a_sub_agent_is_marked_nested(self):
        outer, leaf = run_id(), run_id()
        _, chunks = stream(
            [
                tool_start_event("get_best_flights", outer),
                tool_start_event("flight_information_tool", leaf, parent_ids=[outer]),
                tool_end_event("flight_information_tool", leaf, "[]", parent_ids=[outer]),
                tool_end_event("get_best_flights", outer, "prose"),
            ]
        )
        leaf_payload, outer_payload = of_type(chunks, "tool_end")

        assert leaf_payload["nested"] is True
        assert outer_payload["nested"] is False


class TestFailures:
    def test_an_exception_becomes_a_single_error_chunk(self):
        class Exploding:
            async def astream_events(self, input=None, config=None, **kwargs):
                yield token_event("partial")
                raise RuntimeError("429 Resource exhausted")

        chunks = drain(supervisor.astream_supervisor(Exploding(), {}, "hi"))

        assert of_type(chunks, "token") == [{"text": "partial"}]
        assert of_type(chunks, "error") == [{"message": "429 Resource exhausted", "type": "RuntimeError"}]

    def test_no_done_chunk_follows_an_error(self):
        """`done` means the turn completed; a client must not treat a failure as one."""

        class Exploding:
            async def astream_events(self, input=None, config=None, **kwargs):
                raise RuntimeError("boom")
                yield  # pragma: no cover - unreachable, makes this an async generator

        chunks = drain(supervisor.astream_supervisor(Exploding(), {}, "hi"))

        assert [c["event"] for c in chunks] == ["error"]

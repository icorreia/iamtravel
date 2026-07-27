"""Tests for the agent layer (`iamengine/agents/`).

No LLM is ever called here. What is worth testing at this level is the wiring
the code owns — which tools are registered, what the prompts commit to, and how
a model reply is unwrapped — not the model's behaviour.
"""

import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, SystemMessage

from iamengine.agents import flight_agent, season_agent, supervisor


def message(text="", **kwargs):
    """A real `AIMessage`, not a stand-in.

    How a reply unwraps is exactly what `invoke_supervisor` is being tested on, so
    the message has to carry langchain's own `.text`/`.content_blocks` behaviour —
    a hand-rolled double would happily model shapes the real class never produces.
    """
    return AIMessage(content=text, **kwargs)


class FakeAgent:
    """Stands in for a compiled agent: records the call, returns a canned reply."""

    def __init__(self, reply="canned reply"):
        self.reply = reply
        self.calls = []

    def invoke(self, input=None, config=None):  # shadows builtin `input`, matching the real agent signature
        self.calls.append({"input": input, "config": config})
        return {"messages": [message(self.reply)]}


def registered_tool_names(compiled_agent):
    node = compiled_agent.nodes.get("tools")
    tools_by_name = getattr(getattr(node, "bound", node), "_tools_by_name", None)
    if tools_by_name is None:
        pytest.skip("langgraph internals changed; cannot introspect registered tools")
    return sorted(tools_by_name)


class TestSupervisorConstruction:
    def test_registers_both_sub_agents_as_tools(self):
        assert registered_tool_names(supervisor.get_supervisor()) == ["get_best_flights", "get_best_season"]

    def test_is_checkpointed_so_the_conversation_has_memory(self):
        assert supervisor.get_supervisor().checkpointer is supervisor.memory

    def test_each_call_returns_a_fresh_graph_sharing_one_memory(self):
        first, second = supervisor.get_supervisor(), supervisor.get_supervisor()

        assert first is not second
        assert first.checkpointer is second.checkpointer


class TestSupervisorPrompt:
    """The prompt is the contract with the sub-agents; these are the parts other
    modules depend on (IATA codes, ISO dates, a currency code, today's date)."""

    def test_injects_todays_date(self):
        assert datetime.now().strftime("%Y-%m-%d") in supervisor.build_system_prompt()

    def test_resolves_the_date_when_called_not_when_imported(self):
        """The server compiles one supervisor and keeps it past midnight, so the
        date has to come from the call rather than from module import time."""
        rendered = supervisor.build_system_prompt(date(2027, 1, 1))

        assert "2027-01-01" in rendered
        assert datetime.now().strftime("%Y-%m-%d") not in rendered

    def test_states_the_formats_the_tools_expect(self):
        rendered = supervisor.build_system_prompt()

        assert "IATA" in rendered
        assert "YYYY-MM-DD" in rendered
        assert "3-letter code" in rendered

    def test_names_both_routing_tools(self):
        rendered = supervisor.build_system_prompt()

        assert "get_best_flights" in rendered
        assert "get_best_season" in rendered

    def test_the_middleware_hands_the_prompt_to_the_model(self):
        """Rendering the prompt is not enough -- it has to reach the model.

        Driven through `create_agent` with a spy model rather than by calling the
        middleware object directly, so this breaks if langchain changes how
        `@dynamic_prompt` is applied.
        """
        seen = []

        class SpyModel(GenericFakeChatModel):
            def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                seen.append(messages)
                return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

        agent = create_agent(
            model=SpyModel(messages=iter([AIMessage(content="ok")])),
            tools=[],
            middleware=[supervisor._todays_date_prompt],
        )
        agent.invoke({"messages": [{"role": "user", "content": "hi"}]})

        system_message = seen[0][0]
        assert isinstance(system_message, SystemMessage)
        assert date.today().isoformat() in system_message.content


class TestInvokeSupervisor:
    def test_wraps_the_question_as_a_user_message(self):
        agent = FakeAgent()
        config = {"configurable": {"thread_id": "abc-123"}}

        supervisor.invoke_supervisor(agent, config, "Flights to Hong Kong?")

        assert agent.calls[0]["input"] == {"messages": [{"role": "user", "content": "Flights to Hong Kong?"}]}

    def test_passes_the_thread_config_through_untouched(self):
        agent = FakeAgent()
        config = {"configurable": {"thread_id": "abc-123"}}

        supervisor.invoke_supervisor(agent, config, "hi")

        assert agent.calls[0]["config"] is config

    def test_returns_the_text_of_the_last_message(self):
        agent = FakeAgent(reply="Cheapest is 620 EUR.")

        assert supervisor.invoke_supervisor(agent, {}, "hi") == "Cheapest is 620 EUR."

    def test_reads_the_last_message_not_the_first(self):
        class MultiMessageAgent:
            def invoke(self, input=None, config=None):  # shadows builtin `input`, matching the real agent signature
                return {"messages": [message("first"), message("last")]}

        assert supervisor.invoke_supervisor(MultiMessageAgent(), {}, "hi") == "last"


class TestRepliesWithoutText:
    """A reply need not contain prose, and unwrapping one must not raise.

    Submitting an empty line produced a HumanMessage the Gemini client discards,
    which came back as a message with zero content blocks — indexing the first one
    crashed the whole REPL.
    """

    @staticmethod
    def _agent(reply_message):
        class Agent:
            def invoke(self, input=None, config=None):  # shadows builtin `input`, matching the real agent signature
                return {"messages": [reply_message]}

        return Agent()

    def test_empty_reply_returns_the_fallback_instead_of_raising(self):
        result = supervisor.invoke_supervisor(self._agent(message("")), {}, "")

        assert result == supervisor.NO_REPLY_MESSAGE

    def test_a_reply_that_is_only_a_tool_call_returns_the_fallback(self):
        only_tool_call = message("", tool_calls=[{"name": "get_best_flights", "args": {}, "id": "1"}])

        assert supervisor.invoke_supervisor(self._agent(only_tool_call), {}, "hi") == supervisor.NO_REPLY_MESSAGE

    def test_text_is_still_returned_when_it_is_not_the_only_block(self):
        mixed = message("Cheapest is 620 EUR.", tool_calls=[{"name": "get_best_flights", "args": {}, "id": "1"}])

        assert supervisor.invoke_supervisor(self._agent(mixed), {}, "hi") == "Cheapest is 620 EUR."


class TestLazyConstruction:
    """The sub-agents build their model on first use, not at import.

    This is what lets the modules be imported without credentials — the property
    the `get_agent()` indirection exists to provide.
    """

    def test_modules_import_without_any_api_key(self):
        """Run in a subprocess: the point is a clean interpreter with no key."""
        env = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GOOGLE_API_KEY")}
        repo_root = Path(__file__).resolve().parent.parent

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import iamengine.agents.flight_agent, iamengine.agents.season_agent, iamengine.agents.supervisor",
            ],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
        )

        assert result.returncode == 0, f"import required a key:\n{result.stderr}"

    def test_building_without_a_key_still_fails_loudly(self, isolated_env):
        """Laziness defers the key requirement; it does not remove it."""
        isolated_env.delenv("GEMINI_API_KEY", raising=False)
        flight_agent.get_agent.cache_clear()

        with pytest.raises(Exception, match=r"[Aa]pi.?key"):
            flight_agent.get_agent()

        flight_agent.get_agent.cache_clear()

    @pytest.mark.parametrize("module", [flight_agent, season_agent])
    def test_agent_is_built_once_and_reused(self, module):
        """`lru_cache` keeps the build-once behaviour of the old module-level form."""
        assert module.get_agent() is module.get_agent()


class TestSubAgentTools:
    """Both wrappers are one-shot: they must not thread config or memory."""

    @pytest.mark.parametrize(
        ("module", "tool_name"),
        [(flight_agent, "get_best_flights"), (season_agent, "get_best_season")],
    )
    def test_delegates_the_question_and_returns_the_reply(self, monkeypatch, module, tool_name):
        fake = FakeAgent(reply="sub-agent answer")
        monkeypatch.setattr(module, "get_agent", lambda: fake)

        tool = getattr(module, tool_name)
        result = tool.invoke({"question": "Lisbon (LIS) to Hong Kong (HKG) on 2026-08-14 in EUR"})

        assert result == "sub-agent answer"
        assert fake.calls[0]["input"] == {
            "messages": [{"role": "user", "content": "Lisbon (LIS) to Hong Kong (HKG) on 2026-08-14 in EUR"}]
        }
        assert fake.calls[0]["config"] is None, "sub-agents are stateless; only the supervisor is checkpointed"

    def test_flight_agent_owns_the_flight_and_currency_tools(self):
        assert registered_tool_names(flight_agent.get_agent()) == [
            "currency_information_tool",
            "flight_information_tool",
        ]

    def test_season_agent_owns_the_weather_and_time_tools(self):
        assert registered_tool_names(season_agent.get_agent()) == ["get_time", "get_weather"]

    @pytest.mark.parametrize(
        ("module", "tool_name"),
        [(flight_agent, "get_best_flights"), (season_agent, "get_best_season")],
    )
    def test_wrapper_takes_a_single_question_argument(self, module, tool_name):
        fields = getattr(module, tool_name).args_schema.model_fields

        assert set(fields) == {"question"}

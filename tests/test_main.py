"""Tests for the CLI REPL (`main.py`).

Importing `main` runs `load_dotenv()`. That is safe here because conftest.py has
already put dummy values in the environment and `load_dotenv()` does not
override variables that are already set.
"""

import pytest

import main


@pytest.fixture
def repl(monkeypatch):
    """Drive the REPL from a scripted list of inputs and capture what it does."""

    class Repl:
        def __init__(self):
            self.asked = []
            self.supervisor = object()

        def run(self, inputs):
            queue = list(inputs)
            monkeypatch.setattr("builtins.input", lambda _prompt: queue.pop(0))
            monkeypatch.setattr(main, "get_supervisor", lambda: self.supervisor)
            monkeypatch.setattr(main, "invoke_supervisor", self._invoke)
            main.main()
            return self

        def _invoke(self, supervisor, config, question):
            self.asked.append({"supervisor": supervisor, "config": config, "question": question})
            return f"answer to: {question}"

    return Repl()


class TestReplLoop:
    def test_exit_command_stops_before_asking_anything(self, repl):
        repl.run(["/exit"])

        assert repl.asked == []

    def test_each_question_is_forwarded_to_the_supervisor(self, repl):
        repl.run(["Flights to Tokyo?", "When should I go?", "/exit"])

        assert [call["question"] for call in repl.asked] == ["Flights to Tokyo?", "When should I go?"]

    def test_default_command_substitutes_the_canned_question(self, repl):
        repl.run(["/default", "/exit"])

        assert repl.asked[0]["question"] == main.DEFAULT_QUESTION

    def test_exit_is_matched_exactly_not_as_a_substring(self, repl):
        repl.run(["please /exit now", "/exit"])

        assert [call["question"] for call in repl.asked] == ["please /exit now"]

    @pytest.mark.parametrize("blank", ["", "   ", "\t"])
    def test_blank_input_is_not_sent_to_the_supervisor(self, repl, blank):
        """A stray Enter reaches the model as a message with no content, which the
        Gemini client drops — the reply then carries no text at all."""
        repl.run([blank, "Flights to Tokyo?", "/exit"])

        assert [call["question"] for call in repl.asked] == ["Flights to Tokyo?"]

    def test_surrounding_whitespace_is_stripped_from_a_question(self, repl):
        repl.run(["  Flights to Tokyo?  ", "/exit"])

        assert repl.asked[0]["question"] == "Flights to Tokyo?"

    def test_exit_still_works_with_surrounding_whitespace(self, repl):
        repl.run(["  /exit  "])

        assert repl.asked == []


class TestConversationState:
    def test_one_supervisor_is_reused_for_the_whole_session(self, repl):
        repl.run(["first", "second", "third", "/exit"])

        assert {id(call["supervisor"]) for call in repl.asked} == {id(repl.supervisor)}

    def test_one_thread_id_is_reused_for_the_whole_session(self, repl):
        """The thread_id is what gives the supervisor its memory; a new one per
        question would silently reset the conversation."""
        repl.run(["first", "second", "/exit"])

        thread_ids = {call["config"]["configurable"]["thread_id"] for call in repl.asked}
        assert len(thread_ids) == 1

    def test_separate_sessions_get_different_thread_ids(self, repl, monkeypatch):
        repl.run(["first", "/exit"])
        first_id = repl.asked[0]["config"]["configurable"]["thread_id"]

        repl.asked.clear()
        repl.run(["second", "/exit"])
        second_id = repl.asked[0]["config"]["configurable"]["thread_id"]

        assert first_id != second_id


class TestOutput:
    def test_answers_are_printed_to_the_user(self, repl, capsys):
        repl.run(["Flights to Tokyo?", "/exit"])

        out = capsys.readouterr().out
        assert "answer to: Flights to Tokyo?" in out

    def test_default_command_tells_the_user_what_it_substituted(self, repl, capsys):
        repl.run(["/default", "/exit"])

        assert main.DEFAULT_QUESTION in capsys.readouterr().out

    def test_goodbye_is_printed_on_exit(self, repl, capsys):
        repl.run(["/exit"])

        assert "Goodbye!" in capsys.readouterr().out


class TestSignalHandler:
    def test_sigint_says_goodbye_and_exits_cleanly(self, capsys):
        with pytest.raises(SystemExit) as exit_info:
            main.signal_handler(2, None)

        assert exit_info.value.code == 0
        assert "Goodbye!" in capsys.readouterr().out

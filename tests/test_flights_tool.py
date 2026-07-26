"""Tests for the `flight_information_tool` dispatcher (`iamengine/tools/flightsearch/search.py`).

This tool is the one piece of real branching logic in the project: it normalizes
its arguments, validates the dates, and picks a backend based on which API key
is present. The backends themselves are stubbed out here — they have their own
test modules.
"""

import pytest

from iamengine.tools.flightsearch import search

BASE_ARGS = {
    "current_country_code": "pt",
    "current_city": "Lisbon, Portugal",
    "destination": "Hong Kong",
    "departure_airport_code": "LIS",
    "arrival_airport_code": "HKG",
    "outbound_date": "2026-08-14",
    "currency": "EUR",
}


def call_tool(**overrides):
    return search.flight_information_tool.invoke({**BASE_ARGS, **overrides})


@pytest.fixture
def captured_backends(monkeypatch):
    """Replace both backends with recorders, so we can see which one ran."""
    calls = {}

    def make_stub(name):
        def stub(*args):
            calls[name] = args
            return f"{name} result"

        return stub

    monkeypatch.setattr(search.serperdev_search, "get_flight_data", make_stub("serperdev"))
    monkeypatch.setattr(search.serpapi_search, "get_flight_data", make_stub("serpapi"))
    return calls


class TestDateValidation:
    @pytest.mark.parametrize("value", ["2026-08-14", "2026-01-01", "2026-12-31"])
    def test_accepts_iso_dates(self, value):
        assert search._valid_date(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            "14-08-2026",  # day first
            "2026/08/14",  # wrong separator
            "August 14, 2026",  # natural language
            "2026-13-01",  # month out of range
            "2026-02-30",  # day out of range for the month
            "",  # missing
            "next friday",  # unconverted user phrasing
        ],
    )
    def test_rejects_everything_else(self, value):
        assert search._valid_date(value) is False


class TestArgumentNormalization:
    def test_codes_and_currency_are_upper_cased_and_stripped(self, captured_backends):
        call_tool(
            departure_airport_code=" lis ",
            arrival_airport_code="hkg",
            currency=" eur",
            outbound_date=" 2026-08-14 ",
        )

        _, _, _, departure, arrival, outbound, currency, return_leg = captured_backends["serpapi"]
        assert (departure, arrival, currency) == ("LIS", "HKG", "EUR")
        assert outbound == "2026-08-14"
        assert return_leg == ""

    def test_whitespace_only_return_date_means_one_way(self, captured_backends):
        call_tool(return_date="   ")

        assert captured_backends["serpapi"][-1] == ""


class TestDateErrors:
    """Bad dates must come back as instructions to the agent, never as raises.

    The agent's only recovery path is to read the string and re-ask the user, so
    the message has to name the offending value and the expected format.
    """

    def test_invalid_outbound_date_returns_guidance(self, captured_backends):
        result = call_tool(outbound_date="14/08/2026")

        assert "Invalid outbound_date '14/08/2026'" in result
        assert "YYYY-MM-DD" in result
        assert not captured_backends, "no backend should be called with an invalid date"

    def test_invalid_return_date_returns_guidance(self, captured_backends):
        result = call_tool(return_date="28th of August")

        assert "Invalid return_date '28th of August'" in result
        assert "YYYY-MM-DD" in result
        assert not captured_backends

    def test_return_before_departure_is_rejected(self, captured_backends):
        result = call_tool(outbound_date="2026-08-14", return_date="2026-08-01")

        assert "2026-08-01" in result and "2026-08-14" in result
        assert "before the departure date" in result
        assert not captured_backends

    def test_same_day_return_is_allowed(self, captured_backends):
        call_tool(outbound_date="2026-08-14", return_date="2026-08-14")

        assert "serpapi" in captured_backends


class TestBackendSelection:
    """SerpApi is checked first on purpose.

    `SERPER_DEV_API_KEY` is also what `currency_information_tool` needs, so
    setting it for currency must not silently move flight search onto the
    Serper.dev backend. Serper.dev is the fallback for setups that have no
    SerpApi key at all.
    """

    def test_serpapi_takes_priority_when_both_keys_are_set(self, captured_backends):
        result = call_tool()

        assert result == "serpapi result"
        assert "serperdev" not in captured_backends

    def test_falls_back_to_serperdev_when_only_that_key_is_set(self, serperdev_only, captured_backends):
        result = call_tool()

        assert result == "serperdev result"
        assert "serpapi" not in captured_backends

    def test_returns_message_when_no_key_is_set(self, no_flight_api_keys, captured_backends):
        result = call_tool()

        assert result == "No flight information available."
        assert not captured_backends

    def test_both_backends_receive_the_same_argument_order(self, captured_backends, serperdev_only):
        """The two backends share a signature; a drift here would be silent.

        SerpApi's side of this is covered by the default path above, which now
        routes to it; this pins the Serper.dev fallback against the same tuple.
        """
        call_tool(return_date="2026-08-28")

        assert captured_backends["serperdev"] == (
            "pt",
            "Lisbon, Portugal",
            "Hong Kong",
            "LIS",
            "HKG",
            "2026-08-14",
            "EUR",
            "2026-08-28",
        )


class TestToolSchema:
    """The supervisor relies on the tool's declared schema to fill arguments."""

    def test_required_and_optional_arguments(self):
        schema = flight_information_tool_schema()

        assert schema["return_date"] is False, "return_date must stay optional (one-way trips)"
        for name in (
            "current_country_code",
            "current_city",
            "destination",
            "departure_airport_code",
            "arrival_airport_code",
            "outbound_date",
            "currency",
        ):
            assert schema[name] is True, f"{name} must be required"


def flight_information_tool_schema():
    """Map each argument name to whether it is required."""
    fields = search.flight_information_tool.args_schema.model_fields
    return {name: field.is_required() for name, field in fields.items()}

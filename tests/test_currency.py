"""Tests for the currency exchange-rate tool (`iamengine/tools/currency.py`)."""

import json

import pytest
import responses

from iamengine.tools import currency

SERPER_URL = "https://google.serper.dev/search"

SAMPLE_RESPONSE = {
    "organic": [
        {"title": "XE", "snippet": "1 EUR = 8.85 HKD as of today."},
        {"title": "Wise", "snippet": "Convert EUR to HKD at the mid-market rate."},
    ]
}


class TestExtractCurrencyInfo:
    def test_joins_every_snippet(self):
        summary = currency.extract_currency_info(SAMPLE_RESPONSE)

        assert summary == "1 EUR = 8.85 HKD as of today.\n\nConvert EUR to HKD at the mid-market rate."

    def test_skips_results_without_a_snippet(self):
        summary = currency.extract_currency_info({"organic": [{"title": "No snippet"}, {"snippet": "Kept."}]})

        assert summary == "Kept."

    @pytest.mark.parametrize("payload", [{}, {"organic": []}, {"organic": None}])
    def test_empty_or_missing_results_return_an_empty_string(self, payload):
        assert currency.extract_currency_info(payload) == ""


class TestGetCurrencyData:
    @responses.activate
    def test_query_asks_for_the_requested_pair(self):
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        currency.get_currency_data("EUR", "HKD")

        body = json.loads(responses.calls[0].request.body)
        assert body["q"] == "1 EUR to HKD exchange rate"

    @responses.activate
    def test_returns_the_extracted_summary(self):
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        summary = currency.get_currency_data("EUR", "HKD")

        assert "1 EUR = 8.85 HKD as of today." in summary

    @responses.activate
    @pytest.mark.parametrize(
        ("payload", "case"),
        [
            ({}, "no organic key at all"),
            ({"organic": []}, "empty result list"),
            ({"organic": [{"title": "No snippet here"}]}, "results with no snippets"),
            ({"message": "Unauthorized"}, "API error body"),
        ],
    )
    def test_unusable_results_name_the_pair_instead_of_returning_empty(self, payload, case):
        """An empty scrape reads to the agent like "there is no such rate".

        Every one of these cases — rejected key, rate limit, genuinely nothing
        found — collapses to "" without this. Mirrors serpapi_search's
        "No flights found for ..." message.
        """
        responses.post(SERPER_URL, json=payload)

        summary = currency.get_currency_data("EUR", "HKD")

        assert summary == "No exchange rate found for EUR to HKD.", case

    @responses.activate
    def test_a_usable_result_is_returned_unchanged(self):
        """The guard must not fire when there is something to report."""
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        summary = currency.get_currency_data("EUR", "HKD")

        assert "No exchange rate found" not in summary
        assert "1 EUR = 8.85 HKD as of today." in summary

    @responses.activate
    def test_authenticates_with_the_shared_serper_dev_key(self, isolated_env):
        """Currency and flight search hit the same Serper.dev endpoint, so they
        must read the same variable — the one `.env.example` defines."""
        isolated_env.setenv("SERPER_DEV_API_KEY", "shared-serper-key")
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        currency.get_currency_data("EUR", "HKD")

        assert responses.calls[0].request.headers["X-API-KEY"] == "shared-serper-key"

    @responses.activate
    def test_does_not_read_the_old_currency_specific_key(self, isolated_env):
        """Guards against `SERPER_API_KEY` creeping back in.

        Asserts which variable is read, nothing about success or failure: with
        the correct name removed and only the old one set, its value must not
        reach the wire. `SERPER_DEV_API_KEY` is unset here purely so that the
        old name is the only candidate left in the environment.
        """
        isolated_env.delenv("SERPER_DEV_API_KEY", raising=False)
        isolated_env.setenv("SERPER_API_KEY", "stale-currency-key")
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        currency.get_currency_data("EUR", "HKD")

        assert responses.calls[0].request.headers.get("X-API-KEY") != "stale-currency-key"


class TestCurrencyTool:
    @responses.activate
    def test_tool_returns_the_summary(self):
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        result = currency.currency_information_tool.invoke({"currency": "EUR", "destination_currency": "HKD"})

        assert "1 EUR = 8.85 HKD as of today." in result

    def test_both_arguments_are_required(self):
        fields = currency.currency_information_tool.args_schema.model_fields

        assert set(fields) == {"currency", "destination_currency"}
        assert all(field.is_required() for field in fields.values())

    @responses.activate
    def test_missing_key_returns_a_message_instead_of_an_empty_summary(self, isolated_env):
        """Mirrors flight_information_tool's "No flight information available."

        Without the key the search is rejected and the scrape yields "", which
        the agent cannot distinguish from a lookup that found nothing.
        """
        isolated_env.delenv("SERPER_DEV_API_KEY", raising=False)
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        result = currency.currency_information_tool.invoke({"currency": "EUR", "destination_currency": "HKD"})

        assert result == "No exchange rate information available."

    @responses.activate
    def test_missing_key_short_circuits_before_any_request(self, isolated_env):
        """No point spending a round trip on a call that cannot authenticate."""
        isolated_env.delenv("SERPER_DEV_API_KEY", raising=False)
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        currency.currency_information_tool.invoke({"currency": "EUR", "destination_currency": "HKD"})

        # `responses.CallList` has no __eq__ against a plain list, so `== []`
        # would be False even when empty. Check emptiness directly.
        assert not responses.calls

    @responses.activate
    def test_unusable_results_reach_the_agent_as_a_message(self):
        """The two failure modes are distinct, and both must be legible.

        Missing key -> "No exchange rate information available."
        Search found nothing -> "No exchange rate found for EUR to HKD."
        """
        responses.post(SERPER_URL, json={"organic": []})

        result = currency.currency_information_tool.invoke({"currency": "EUR", "destination_currency": "HKD"})

        assert result == "No exchange rate found for EUR to HKD."

    @responses.activate
    def test_empty_key_is_treated_as_missing(self, isolated_env):
        """An unset variable and one set to "" are the same failure."""
        isolated_env.setenv("SERPER_DEV_API_KEY", "")
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        result = currency.currency_information_tool.invoke({"currency": "EUR", "destination_currency": "HKD"})

        assert result == "No exchange rate information available."

"""Tests for the currency exchange-rate tool (`tools/currency.py`)."""

import json

import pytest
import responses

from tools import currency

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
    def test_reads_its_key_from_serper_api_key(self, isolated_env):
        """Pins the known env-var mismatch documented in README.md.

        This module reads `SERPER_API_KEY`, while the rest of the project (and
        `.env.example`) uses `SERPER_DEV_API_KEY`. Until that is reconciled,
        this test is what will fail if the name changes on either side.
        """
        isolated_env.setenv("SERPER_API_KEY", "currency-specific-key")
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        currency.get_currency_data("EUR", "HKD")

        assert responses.calls[0].request.headers["X-API-KEY"] == "currency-specific-key"

    @responses.activate
    def test_serper_dev_api_key_alone_does_not_authenticate_the_call(self, isolated_env):
        """The other half of the same mismatch: the shared key is not picked up."""
        isolated_env.delenv("SERPER_API_KEY", raising=False)
        isolated_env.setenv("SERPER_DEV_API_KEY", "shared-serper-key")
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        currency.get_currency_data("EUR", "HKD")

        assert responses.calls[0].request.headers.get("X-API-KEY") != "shared-serper-key"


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

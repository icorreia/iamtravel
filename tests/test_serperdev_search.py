"""Tests for the Serper.dev flight backend (`iamengine/tools/flightsearch/serperdev_search.py`)."""

import json

import pytest
import responses

from iamengine.tools.flightsearch import serperdev_search

SERPER_URL = "https://google.serper.dev/search"

SAMPLE_RESPONSE = {
    "organic": [
        {
            "title": "Cheap flights Lisbon to Hong Kong",
            "link": "https://www.example.com/flights",
            "snippet": "Prices from 620 EUR round trip.",
        },
        {
            "title": "Google Flights",
            "link": "https://www.google.com/travel/flights?q=LIS-HKG",
            "snippet": "Compare LIS to HKG fares.",
        },
        {
            "title": "Another Google Flights page",
            "link": "https://www.google.com/travel/flights?q=other",
            "snippet": "A later result.",
        },
    ]
}


class TestExtractFlightInfo:
    def test_collects_every_snippet(self):
        summary = serperdev_search.extract_flight_info(SAMPLE_RESPONSE)

        assert "Prices from 620 EUR round trip." in summary
        assert "Compare LIS to HKG fares." in summary
        assert "A later result." in summary

    def test_uses_the_first_google_flights_link_only(self):
        summary = serperdev_search.extract_flight_info(SAMPLE_RESPONSE)

        assert "Get flight details from Google Flights: https://www.google.com/travel/flights?q=LIS-HKG" in summary
        assert "q=other" not in summary

    def test_ignores_results_without_a_snippet(self):
        summary = serperdev_search.extract_flight_info(
            {"organic": [{"link": "https://www.example.com"}, {"snippet": "Kept."}]}
        )

        assert summary.strip() == "Kept."

    def test_no_google_flights_link_yields_only_snippets(self):
        summary = serperdev_search.extract_flight_info({"organic": [{"snippet": "Only this."}]})

        # The empty link line is still joined in, so the caller sees a trailing
        # separator. Cosmetic, but pinned here so a change is a deliberate one.
        assert summary == "Only this.\n\n"

    @pytest.mark.parametrize("payload", [{}, {"organic": []}, {"organic": None}])
    def test_empty_or_missing_results_do_not_raise(self, payload):
        assert serperdev_search.extract_flight_info(payload) == ""


class TestGetFlightData:
    @responses.activate
    def test_sends_the_api_key_and_search_parameters(self):
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        serperdev_search.get_flight_data(
            "pt", "Lisbon, Portugal", "Hong Kong", "LIS", "HKG", "2026-08-14", "EUR", "2026-08-28"
        )

        request = responses.calls[0].request
        assert request.headers["X-API-KEY"] == "test-serper-dev-key"
        assert request.headers["Content-Type"] == "application/json"

        body = json.loads(request.body)
        assert body["departure_id"] == "LIS"
        assert body["arrival_id"] == "HKG"
        assert body["outbound_date"] == "2026-08-14"
        assert body["return_date"] == "2026-08-28"
        assert body["currency"] == "EUR"
        assert body["gl"] == "pt"
        assert body["location"] == "pt"

    @responses.activate
    def test_round_trip_query_mentions_both_dates(self):
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        serperdev_search.get_flight_data(
            "pt", "Lisbon, Portugal", "Hong Kong", "LIS", "HKG", "2026-08-14", "EUR", "2026-08-28"
        )

        query = json.loads(responses.calls[0].request.body)["q"]
        assert "departing 2026-08-14" in query
        assert "returning 2026-08-28" in query

    @responses.activate
    def test_one_way_query_omits_the_return_leg(self):
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        serperdev_search.get_flight_data("pt", "Lisbon, Portugal", "Hong Kong", "LIS", "HKG", "2026-08-14", "EUR")

        body = json.loads(responses.calls[0].request.body)
        assert "departing 2026-08-14" in body["q"]
        assert "returning" not in body["q"]
        assert body["return_date"] == ""

    @responses.activate
    def test_query_names_both_cities_airports_and_currency(self):
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        serperdev_search.get_flight_data("pt", "Lisbon, Portugal", "Hong Kong", "LIS", "HKG", "2026-08-14", "EUR")

        query = json.loads(responses.calls[0].request.body)["q"]
        assert "Lisbon, Portugal (LIS)" in query
        assert "Hong Kong (HKG)" in query
        assert "in EUR" in query

    @responses.activate
    def test_returns_the_extracted_summary(self):
        responses.post(SERPER_URL, json=SAMPLE_RESPONSE)

        summary = serperdev_search.get_flight_data(
            "pt", "Lisbon, Portugal", "Hong Kong", "LIS", "HKG", "2026-08-14", "EUR"
        )

        assert "Prices from 620 EUR round trip." in summary

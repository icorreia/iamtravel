"""Tests for the SerpApi flight backend (`iamengine/tools/flightsearch/serpapi_search.py`).

This backend talks through the `serpapi.Client` object rather than `requests`,
so the client is stubbed instead of the HTTP layer.
"""

import json
from typing import ClassVar

import pytest
import requests
import serpapi

from iamengine.tools.flightsearch import serpapi_search

SAMPLE_FLIGHT = {"price": 620, "total_duration": 900, "flights": [{"airline": "TAP"}]}


class FakeClient:
    """Records the params it was constructed and searched with."""

    instances: ClassVar[list["FakeClient"]] = []

    def __init__(self, api_key=None):
        self.api_key = api_key
        self.params = None
        self.result = {}
        self.raises = None
        FakeClient.instances.append(self)

    def search(self, params):
        self.params = params
        if self.raises:
            raise self.raises
        return self.result


def serpapi_http_error(status_code: int, body) -> serpapi.HTTPError:
    """Build the real exception the SDK raises, from a real response body.

    Constructed rather than faked so that the parsing this project relies on
    (`.error` / `.status_code`) is the SDK's own, not a stand-in for it.
    """
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps(body).encode() if body is not None else b"<html>nope</html>"
    return serpapi.HTTPError(requests.exceptions.HTTPError(f"{status_code} Client Error", response=response))


@pytest.fixture
def fake_client(monkeypatch):
    FakeClient.instances = []

    def factory(api_key=None):
        client = FakeClient(api_key=api_key)
        client.result = factory.result
        client.raises = factory.raises
        return client

    factory.result = {"best_flights": [SAMPLE_FLIGHT]}
    factory.raises = None
    monkeypatch.setattr(serpapi_search.serpapi, "Client", factory)
    return factory


def search(return_date="", **kwargs):
    return serpapi_search.get_flight_data(
        kwargs.get("country", "pt"),
        "Lisbon, Portugal",
        "Hong Kong",
        "LIS",
        "HKG",
        "2026-08-14",
        "EUR",
        return_date,
    )


class TestRequestParameters:
    def test_client_is_built_with_the_serpapi_key(self, fake_client):
        search()

        assert FakeClient.instances[0].api_key == "test-serpapi-key"

    def test_common_params(self, fake_client):
        search()

        params = FakeClient.instances[0].params
        assert params["engine"] == "google_flights"
        assert params["departure_id"] == "LIS"
        assert params["arrival_id"] == "HKG"
        assert params["currency"] == "EUR"
        assert params["outbound_date"] == "2026-08-14"

    def test_one_way_uses_type_2_and_sends_no_return_date(self, fake_client):
        search(return_date="")

        params = FakeClient.instances[0].params
        assert params["type"] == "2"
        assert "return_date" not in params

    def test_round_trip_uses_type_1_and_sends_the_return_date(self, fake_client):
        search(return_date="2026-08-28")

        params = FakeClient.instances[0].params
        assert params["type"] == "1"
        assert params["return_date"] == "2026-08-28"

    def test_the_date_is_not_sent_under_the_old_inbound_name(self, fake_client):
        """`inbound_date` was the old internal name and is not a google_flights param.

        Sending it under that name left type=1 without its required date, which the
        engine answers with a 400 rather than an empty result.
        """
        search(return_date="2026-08-28")

        assert "inbound_date" not in FakeClient.instances[0].params


class TestResultHandling:
    def test_returns_best_flights_as_json(self, fake_client):
        result = search()

        assert json.loads(result) == [SAMPLE_FLIGHT]

    def test_falls_back_to_other_flights(self, fake_client):
        fake_client.result = {"best_flights": [], "other_flights": [SAMPLE_FLIGHT]}

        assert json.loads(search()) == [SAMPLE_FLIGHT]

    def test_prefers_best_flights_over_other_flights(self, fake_client):
        other = {"price": 999}
        fake_client.result = {"best_flights": [SAMPLE_FLIGHT], "other_flights": [other]}

        assert json.loads(search()) == [SAMPLE_FLIGHT]

    @pytest.mark.parametrize(
        "payload",
        [{}, {"best_flights": []}, {"best_flights": [], "other_flights": []}, {"error": "quota exceeded"}],
    )
    def test_no_results_returns_a_message_naming_the_route(self, fake_client, payload):
        fake_client.result = payload

        result = search()

        assert result == "No flights found for LIS to HKG on 2026-08-14."


class TestHTTPFailures:
    """A rejected request must reach the agent as text, not as a traceback."""

    def test_rejection_returns_serpapis_explanation(self, fake_client):
        message = "Missing query `return_date` parameter."
        fake_client.raises = serpapi_http_error(400, {"error": message})

        result = search(return_date="2026-08-28")

        assert message in result
        assert "LIS" in result and "HKG" in result

    def test_unparseable_body_falls_back_to_the_status_code(self, fake_client):
        fake_client.raises = serpapi_http_error(502, None)

        result = search()

        assert "HTTP 502" in result

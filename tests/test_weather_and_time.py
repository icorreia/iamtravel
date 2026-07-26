"""Tests for the two season-agent leaf tools (`tools/weather.py`, `iamengine/tools/time.py`)."""

import pytest
import responses
from requests.exceptions import HTTPError

from iamengine.tools.time import get_time
from iamengine.tools.weather import get_weather

OWM_URL = "https://api.openweathermap.org/data/2.5/weather"

SAMPLE_WEATHER = {
    "weather": [{"description": "scattered clouds"}, {"description": "ignored second entry"}],
    "main": {"temp": 21.5, "humidity": 60},
}


class TestGetWeather:
    @responses.activate
    def test_formats_description_and_temperature(self):
        responses.get(OWM_URL, json=SAMPLE_WEATHER)

        assert get_weather.invoke({"city": "Lisbon"}) == "scattered clouds, 21.5°C"

    @responses.activate
    def test_requests_metric_units_with_the_api_key(self):
        responses.get(OWM_URL, json=SAMPLE_WEATHER)

        get_weather.invoke({"city": "Hong Kong"})

        params = responses.calls[0].request.params
        assert params["q"] == "Hong Kong"
        assert params["units"] == "metric"
        assert params["appid"] == "test-owm-key"

    @responses.activate
    @pytest.mark.parametrize("status", [401, 404, 429, 500])
    def test_http_errors_propagate(self, status):
        """`raise_for_status()` means the agent sees a raised tool error, not a
        string it could recover from. Pinned so a change here is deliberate."""
        responses.get(OWM_URL, json={"message": "nope"}, status=status)

        with pytest.raises(HTTPError):
            get_weather.invoke({"city": "Nowhere"})


class TestGetTime:
    def test_is_still_a_hardcoded_stub(self):
        """`iamengine/tools/time.py` is a placeholder. This test documents that, and will
        fail the moment someone wires up a real implementation."""
        assert get_time.invoke({"city": "Lisbon"}) == "It's 9am in Lisbon!"
        assert get_time.invoke({"city": "Tokyo"}) == "It's 9am in Tokyo!"

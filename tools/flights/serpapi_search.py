import json
import os

import serpapi


def get_flight_data(
    current_country_code: str,
    current_city: str,
    destination: str,
    departure_airport_code: str,
    arrival_airport_code: str,
    outbound_date: str,
    currency: str,
    return_date: str = "",
) -> str:
    client = serpapi.Client(api_key=os.getenv("SERP_API_KEY"))

    # google_flights types: "1" = round trip (requires return_date), "2" = one way.
    params = {
        "engine": "google_flights",
        "departure_id": departure_airport_code,
        "arrival_id": arrival_airport_code,
        "currency": currency,
        "type": "1" if return_date else "2",
        "outbound_date": outbound_date,
    }
    if return_date:
        # google_flights requires this whenever type=1; omitting it (or sending it under
        # any other name) is a 400, not an empty result.
        params["return_date"] = return_date

    try:
        results = client.search(params)
    except serpapi.HTTPError as e:
        # SerpApi explains the rejection in the response body, which the SDK parses onto
        # the exception but leaves out of str(e). Surface it instead of raising, so the
        # agent can act on it rather than tearing down the whole run.
        detail = e.error or f"HTTP {e.status_code}"
        return f"Flight search failed for {departure_airport_code} to {arrival_airport_code}: {detail}"

    flights = results.get("best_flights") or results.get("other_flights")
    if not flights:
        return f"No flights found for {departure_airport_code} to {arrival_airport_code} on {outbound_date}."

    return json.dumps(flights, indent=4)

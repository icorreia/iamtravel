import os
import serpapi
import json

def get_flight_data(current_country_code: str, current_city: str, destination: str,
                    departure_airport_code: str, arrival_airport_code: str,
                    outbound_date: str, currency: str, inbound_date: str = "") -> dict:
    client = serpapi.Client(api_key=os.getenv("SERP_API_KEY"))

    # google_flights types: "1" = round trip (requires inbound_date), "2" = one way.
    params = {
        "engine": "google_flights",
        "departure_id": departure_airport_code,
        "arrival_id": arrival_airport_code,
        "currency": currency,
        "type": "1" if inbound_date else "2",
        "outbound_date": outbound_date
    }
    if inbound_date:
        params["inbound_date"] = inbound_date

    results = client.search(params)

    flights = results.get("best_flights") or results.get("other_flights")
    if not flights:
        return f"No flights found for {departure_airport_code} to {arrival_airport_code} on {outbound_date}."

    return json.dumps(flights, indent=4)
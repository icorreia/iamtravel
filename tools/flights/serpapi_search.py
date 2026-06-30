import os
import serpapi
import json

def get_flight_data(current_country_code: str, current_city: str, destination: str) -> dict:
    client = serpapi.Client(api_key=os.getenv("SERP_API_KEY"))
    results = client.search({
        "engine": "google_flights",
        "departure_id": "LIS",
        "arrival_id": "HKG",
        "currency": "EUR",
        "type": "2",
        "outbound_date": "2026-07-03",
        "inbound_date": "2026-07-03"
    })

    best_flights = json.dumps(results["best_flights"], indent=4)
    return best_flights
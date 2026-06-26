import os
import serpapi
import json

def extract_flight_info(response_json: dict) -> str:
    summary = []
    link_summary = ''
    if organic_results := response_json.get("organic"):
        for result in organic_results:
            link = result.get("link", "")
            if link_summary == '' and link.startswith("https://www.google.com/travel/flights"):
                link_summary = f"Get flight details from Google Flights: {link}"

            if snippet := result.get("snippet"):
                summary.append(f"{snippet}")

    summary.append(link_summary)
    return "\n\n".join(summary)


def get_flight_data(current_country_code: str, current_city: str, destination: str) -> dict:
    client = serpapi.Client(api_key=os.getenv("SERP_API_KEY"))
    results = client.search({
        "engine": "google_flights",
        "departure_id": "LIS",
        "arrival_id": "HKG",
        "currency": "EUR",
        "type": "2",
        "outbound_date": "2026-06-27"
    })

    best_flights = json.dumps(results["best_flights"], indent=4)

    print(best_flights)

    #summary = extract_flight_info(results.json())

    return best_flights
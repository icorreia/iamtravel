import requests
import os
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
    url = "https://google.serper.dev/search"

    payload = json.dumps({
        "q": f"{current_city} to {destination} prices of flights",
        "location": current_country_code,
        "gl": current_country_code,
        "engine": "google_flights",
        "hl": "en",
        "departure_id": current_city,
        "arrival_id": destination
    })
    headers = {
        'X-API-KEY': os.getenv("SERPER_DEV_API_KEY"),
        'Content-Type': 'application/json'
    }

    response = requests.request("POST", url, headers=headers, data=payload)

    pretty_json = json.dumps(response.json(), indent=4)
    print(pretty_json)

    summary = extract_flight_info(response.json())

    return summary
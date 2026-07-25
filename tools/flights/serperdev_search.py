import json
import os

import requests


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


def get_flight_data(
    current_country_code: str,
    current_city: str,
    destination: str,
    departure_airport_code: str,
    arrival_airport_code: str,
    outbound_date: str,
    currency: str,
    inbound_date: str = "",
) -> dict:
    url = "https://google.serper.dev/search"

    trip = f"departing {outbound_date}"
    if inbound_date:
        trip += f" returning {inbound_date}"

    payload = json.dumps(
        {
            "q": f"{current_city} ({departure_airport_code}) to {destination} ({arrival_airport_code}) "
            f"flight prices in {currency} {trip}",
            "location": current_country_code,
            "gl": current_country_code,
            "engine": "google_flights",
            "hl": "en",
            "departure_id": departure_airport_code,
            "arrival_id": arrival_airport_code,
            "outbound_date": outbound_date,
            "inbound_date": inbound_date,
            "currency": currency,
        }
    )
    headers = {'X-API-KEY': os.getenv("SERPER_DEV_API_KEY"), 'Content-Type': 'application/json'}

    response = requests.request("POST", url, headers=headers, data=payload)

    pretty_json = json.dumps(response.json(), indent=4)
    print(pretty_json)

    summary = extract_flight_info(response.json())

    return summary

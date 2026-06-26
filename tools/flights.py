from langchain.tools import tool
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
        "departure_id": current_city,
        "arrival_id": destination,
    })
    headers = {
        'X-API-KEY': os.getenv("SERPER_API_KEY"),
        'Content-Type': 'application/json'
    }

    response = requests.request("POST", url, headers=headers, data=payload)
    summary = extract_flight_info(response.json())

    return summary


@tool
def flight_information_tool(current_country_code: str, current_city: str, destination: str) -> str:
    """Fetch the flight information for a given route from the search results.
       This tool should be called EXACTLY ONCE per user request.
       Use ONLY the current_city specified by the user - do not make additional calls with other cities.
       Understand the results and suggest estimated flight prices and provide a google flights link.
       Only summarize information that matches the specified current_city and destination.
       Ignore summary that does not hold these values.

    Args:
        current_country_code: The ISO country code of the starting location eg "pt"
        current_city: The starting city for the flight eg "Lisbon, Portugal"
        destination: The destination city for the flight eg "Paris, France"
    """

    flight_info = get_flight_data(current_country_code, current_city, destination)
    return flight_info
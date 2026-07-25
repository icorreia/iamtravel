import os
from datetime import datetime

from langchain.tools import tool

from . import serpapi_search, serperdev_search


def _valid_date(value: str) -> bool:
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


@tool
def flight_information_tool(
    current_country_code: str,
    current_city: str,
    destination: str,
    departure_airport_code: str,
    arrival_airport_code: str,
    outbound_date: str,
    currency: str,
    inbound_date: str = "",
) -> str:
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
        departure_airport_code: The 3-letter IATA airport code of current_city eg "LIS" for Lisbon
        arrival_airport_code: The 3-letter IATA airport code of destination eg "CDG" for Paris
        outbound_date: The departure date in YYYY-MM-DD format eg "2026-08-14"
        currency: The 3-letter currency code the prices should be returned in eg "EUR"
        inbound_date: The return date in YYYY-MM-DD format. Leave empty for a one-way trip.
    """

    departure_airport_code = departure_airport_code.strip().upper()
    arrival_airport_code = arrival_airport_code.strip().upper()
    currency = currency.strip().upper()
    outbound_date = outbound_date.strip()
    inbound_date = inbound_date.strip()

    if not _valid_date(outbound_date):
        return (
            f"Invalid outbound_date '{outbound_date}'. Ask the user for the departure date and pass it as YYYY-MM-DD."
        )
    if inbound_date and not _valid_date(inbound_date):
        return f"Invalid inbound_date '{inbound_date}'. Pass the return date as YYYY-MM-DD, or leave it empty for a one-way trip."
    if inbound_date and inbound_date < outbound_date:
        return f"The return date {inbound_date} is before the departure date {outbound_date}. Ask the user to clarify the dates."

    # *Order matters*: Currently, SERPER_DEV_API_KEY is required for the currency conversation.
    # Therefore, we need to first check if the SERP_API_KEY is defined, otherwise,
    # it will always default to the usage of SERPER_DEV_API_KEY.
    if os.getenv("SERP_API_KEY"):
        flight_info = serpapi_search.get_flight_data(
            current_country_code,
            current_city,
            destination,
            departure_airport_code,
            arrival_airport_code,
            outbound_date,
            currency,
            inbound_date,
        )
    elif os.getenv("SERPER_DEV_API_KEY"):
        flight_info = serperdev_search.get_flight_data(
            current_country_code,
            current_city,
            destination,
            departure_airport_code,
            arrival_airport_code,
            outbound_date,
            currency,
            inbound_date,
        )
    else:
        return "No flight information available."

    return flight_info

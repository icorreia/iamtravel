from langchain.tools import tool
from . import serperdev_search
from . import serpapi_search
import os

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

    if os.getenv("SERPER_DEV_API_KEY"):
        flight_info = serperdev_search.get_flight_data(current_country_code, current_city, destination)
    elif os.getenv("SERP_API_KEY"):
        flight_info = serpapi_search.get_flight_data(current_country_code, current_city, destination)
    else:
        return "No flight information available."

    return flight_info
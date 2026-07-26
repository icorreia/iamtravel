import json
import os

import requests
from langchain.tools import tool


def extract_currency_info(response_json: dict) -> str:
    summary = []
    if organic_results := response_json.get("organic"):
        for result in organic_results:
            if snippet := result.get("snippet"):
                summary.append(f"{snippet}")

    return "\n\n".join(summary)


def get_currency_data(currency: str, destination_currency: str) -> str:
    url = "https://google.serper.dev/search"

    payload = json.dumps({"q": f"1 {currency} to {destination_currency} exchange rate"})
    headers = {'X-API-KEY': os.getenv("SERPER_DEV_API_KEY"), 'Content-Type': 'application/json'}

    response = requests.request("POST", url, headers=headers, data=payload)
    summary = extract_currency_info(response.json())

    # A rejected key, a rate-limited call and a genuinely empty result set all
    # scrape to "". Mirrors serpapi_search.get_flight_data: name what was looked
    # up, so the agent reports a failed lookup rather than an absent rate.
    if not summary:
        return f"No exchange rate found for {currency} to {destination_currency}."

    return summary


@tool
def currency_information_tool(currency: str, destination_currency: str) -> str:
    """Fetch the exchange rate from one currency to another.
       This tool should be called EXACTLY ONCE per user request.
       Use ONLY the currency specified by the user - do not make additional calls with other currencies.
       Understand the results and suggest exchange rates
       Only summarize information that matches the specified currency and destination_currency.
       Ignore summary that does not hold these values.

    Args:
        currency: The user's currency for the exchange rate eg "USD"
        destination_currency: The destination currency for the exchange rate eg "EUR"
    """

    # Mirrors flight_information_tool: with no key the search would be rejected
    # and the scrape would yield "", which reads to the agent like a successful
    # lookup that found nothing. Say so explicitly instead.
    if not os.getenv("SERPER_DEV_API_KEY"):
        return "No exchange rate information available."

    return get_currency_data(currency, destination_currency)

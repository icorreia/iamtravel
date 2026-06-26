from langchain.tools import tool
import requests
import os
import json

def extract_currency_info(response_json: dict) -> str:
    summary = []
    if organic_results := response_json.get("organic"):
        for result in organic_results:
            if snippet := result.get("snippet"):
                summary.append(f"{snippet}")


    return "\n\n".join(summary)

def get_currency_data(currency: str, destination_currency: str) -> str:
    url = "https://google.serper.dev/search"

    payload = json.dumps({
        "q": f"1 {currency} to {destination_currency} exchange rate"
    })
    headers = {
        'X-API-KEY': os.getenv("SERPER_API_KEY"),
        'Content-Type': 'application/json'
    }

    response = requests.request("POST", url, headers=headers, data=payload)
    summary = extract_currency_info(response.json())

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

    summary = get_currency_data(currency, destination_currency)
    return summary
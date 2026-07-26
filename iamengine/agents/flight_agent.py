from functools import lru_cache

from langchain.agents import create_agent
from langchain_core.tools import tool

from iamengine.tools.currency import currency_information_tool
from iamengine.tools.flightsearch.search import flight_information_tool


@lru_cache(maxsize=1)
def get_agent():
    """Build the flight sub-agent, once per process, on first use.

    Deferred rather than assigned at module level so that importing this module
    does not require a key: `create_agent` resolves the model string eagerly and
    `ChatGoogleGenerativeAI` validates `GEMINI_API_KEY` in its constructor, so a
    module-level call makes `import agents.flight_agent` fail without one.

    `lru_cache` preserves the build-once behaviour of the module-level form —
    without it the agent would be reconstructed on every tool call.
    """
    return create_agent(
        model="google_genai:gemini-3.1-flash-lite",
        system_prompt="""
            You are an expert in booking the best flights.

            Before calling flight_information_tool, convert both the departure city and the
            destination city into their main international airport's 3-letter IATA code
            (e.g. Lisbon -> LIS, Hong Kong -> HKG, Paris -> CDG, New York -> JFK).
            Pass those codes as departure_airport_code and arrival_airport_code, always uppercase.
            If the user already gave a 3-letter code, use it as-is.
            If a city has several airports, pick the main international one.
            If you cannot determine a code with confidence, ask the user for the airport instead of guessing.

            Also pass to flight_information_tool:
                - outbound_date: the departure date, always formatted as YYYY-MM-DD.
                - return_date: the return date, formatted as YYYY-MM-DD. Leave it empty for a one-way trip.
                - currency: the 3-letter code of the currency the user asked prices in (e.g. EUR, USD, GBP).
            Never invent dates or a currency: use the ones given in the request. If the departure date
            or the currency is missing, ask for it instead of guessing.

            Always present the prices, the number of stops and total flight time.
            Report the prices in the requested currency.
        """,
        tools=[currency_information_tool, flight_information_tool],
    )


@tool
def get_best_flights(question: str):
    """Find the best flights to travel to a given destination.

    Use this when the user wants to know what are the cheapest flights to a destination between the given dates,
    which ones present a least travel time, or the best flights within an airline alliance.

    Input: Best flights request, naming the departure and destination cities with their 3-letter IATA
    airport codes, the travel dates as YYYY-MM-DD and the currency (e.g., 'What is the cheapest flight
    from Lisbon (LIS) to Hong Kong (HKG), departing 2026-08-14 and returning 2026-08-28, prices in EUR,
    with SkyTeam')
    """

    result = get_agent().invoke(input={"messages": [{"role": "user", "content": question}]})
    response = result["messages"][-1].content_blocks[0]["text"]

    return response

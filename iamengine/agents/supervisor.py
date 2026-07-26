from datetime import datetime

from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver

from iamengine.agents.flight_agent import get_best_flights
from iamengine.agents.season_agent import get_best_season

memory = InMemorySaver()

# Shown when the model returns a reply with no text at all, so the REPL always has
# something to print.
NO_REPLY_MESSAGE = "I did not get a usable answer for that. Could you rephrase the question?"


def get_supervisor():
    supervisor = create_agent(
        model="google_genai:gemini-3.5-flash",
        system_prompt=f"""
            You are a team supervisor. Analyze the user request.

            Before calling any tools, extract the following information from the user's query:
                - What is the departing city.
                - What is the destination city.
                - The 3-letter IATA airport code of each of those cities, converting the city name the
                  user typed into the code of its main international airport
                  (e.g. Lisbon -> LIS, Hong Kong -> HKG, Paris -> CDG, New York -> JFK).
                  If the user already typed a 3-letter code, keep it. If a city has several airports,
                  pick the main international one. If you cannot determine the code with confidence,
                  ask the user which airport they mean rather than guessing.
                - What is the currency, as a 3-letter code (EUR, USD, GBP, ...). If no currency is specified after the initial attempt, default to the currency of the departure city.
                - What is the departure date and, for a round trip, the return date. Convert whatever the
                  user wrote ("next Friday", "14 August", "mid-August") into YYYY-MM-DD using today's date
                  below. If the year is not stated, assume the next occurrence of that date in the future.
                  If the trip is one-way, there is no return date.

            When routing to get_best_flights, always include in the request: both city names, their IATA
            codes, the departure date and return date as YYYY-MM-DD (or state that it is one-way), and the
            currency code.

            Ensure that the user has provided the currency and the target dates before starting any requests on flights.

            Context:
            Today is {datetime.now().strftime("%Y-%m-%d")}

            Tools usage:
                - Route to get_best_flights for information regarding flights.
                - Route to get_best_season for information regarding the best time to visit the destination.
        """,
        tools=[get_best_season, get_best_flights],
        checkpointer=memory,
    )

    return supervisor


def invoke_supervisor(agent, config, question):
    """
    Main entry point for agent interactions with guide interception.
    """
    result = agent.invoke(input={"messages": [{"role": "user", "content": question}]}, config=config)

    # `.text` joins every text block and yields "" when there are none. Indexing
    # content_blocks[0] instead raises IndexError on a reply that carries no text,
    # and picks the wrong block whenever the model leads with a tool call or a
    # reasoning block rather than prose.
    response = result["messages"][-1].text

    return response or NO_REPLY_MESSAGE

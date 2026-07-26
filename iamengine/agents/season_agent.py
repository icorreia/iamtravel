from functools import lru_cache

from langchain.agents import create_agent
from langchain_core.tools import tool

from iamengine.tools.time import get_time
from iamengine.tools.weather import get_weather


@lru_cache(maxsize=1)
def get_agent():
    """Build the season sub-agent, once per process, on first use.

    See `agents.flight_agent.get_agent` for why construction is deferred.
    """
    return create_agent(
        model="google_genai:gemini-3.1-flash-lite",
        system_prompt="""
            You are an expert in choosing the best season for a destination.
        """,
        tools=[get_weather, get_time],
    )


@tool
def get_best_season(question: str):
    """Find the best season to travel to a given destination.

    Use this when the user wants to know how is the weather in the destination at a certain time of the year,
    what is the low and high seasons, or what is the best time to travel.

    Input: Best season request (e.g., 'When is the perfect time to travel to the Maldives')
    """

    result = get_agent().invoke(input={"messages": [{"role": "user", "content": question}]})
    response = result["messages"][-1].content_blocks[0]["text"]

    return response

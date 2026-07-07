from tools.currency import currency_information_tool
from langchain.agents import create_agent
from tools.flights.flights import flight_information_tool
from langchain_core.tools import tool

agent = create_agent(
    model="google_genai:gemini-3.1-flash-lite",
    system_prompt="""
            You are an expert in booking the best flights.
            
            Always present the prices, the number of stops and total flight time.
        """,
    tools=[currency_information_tool, flight_information_tool]
)

@tool
def get_best_flights(question: str):
    """Find the best flights to travel to a given destination.

    Use this when the user wants to know what are the cheapest flights to a destination between the given dates,
    which ones present a least travel time, or the best flights within an airline alliance.

    Input: Best flights request (e.g., 'What are is the cheapest flight from Lisbon to Hong Kong, with SkyTeam')
    """

    result = agent.invoke(
        input={"messages": [{"role": "user", "content": question}]}
    )
    response = result["messages"][-1].content_blocks[0]["text"]

    return response
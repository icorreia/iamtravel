from agents.flight_agent import get_best_flights
from agents.season_agent import get_best_season
from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver
from datetime import datetime

memory = InMemorySaver()

def get_supervisor():
    supervisor = create_agent(
        model="google_genai:gemini-3.5-flash",
        system_prompt=f"""
            You are a team supervisor. Analyze the user request.
            
            Before calling any tools, extract the following information from the user's query:
                - What is the departing city.
                - What is the destination city.
                - What is the currency. If no currency is specified after the initial attempt, default to the currency of the departure city.
            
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
    result = agent.invoke(
        input={"messages": [{"role": "user", "content": question}]},
        config=config
    )

    response = result["messages"][-1].content_blocks[0]["text"]

    return response
from agents.flight_agent import get_best_flights
from agents.season_agent import get_best_season
from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver

memory = InMemorySaver()

def get_supervisor():
    supervisor = create_agent(
        model="google_genai:gemini-3.1-flash-lite",
        system_prompt="""
            You are a team supervisor. Analyze the user request.
            Route to get_best_flights for information regarding flights.
            Route to get_best_season for information regarding the best time to visit the destination.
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
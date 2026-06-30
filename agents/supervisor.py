from pydantic import BaseModel, Field
from langchain.chat_models import init_chat_model
from tools.currency import currency_information_tool
from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver
from tools.weather import get_weather
from tools.flights.flights import flight_information_tool
from tools.time import get_time

memory = InMemorySaver()

def get_agent():
    agent = create_agent(
        model="google_genai:gemini-3.1-flash-lite",
        system_prompt="""
            You are iAMTravel, a friendly and knowledgeable travel assistant.
        """,
        tools=[currency_information_tool, get_weather, get_time, flight_information_tool],
        checkpointer=memory,
    )

    return agent


def invoke_agent(thread_id, question):
    """
    Main entry point for agent interactions with guide interception.
    """

    config = {"configurable": {"thread_id": thread_id}}
    agent = get_agent()

    result = agent.invoke(
        input={"messages": [{"role": "user", "content": question}]},
        config=config
    )
    response = result["messages"][-1].content_blocks[0]["text"]

    return response
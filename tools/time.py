from langchain_core.tools import tool


@tool
def get_time(city: str) -> str:
    """Get the time for a given city."""
    return f"It's 9am in {city}!"

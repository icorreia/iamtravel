from langchain_core.tools import tool
import requests
import os

@tool
def get_weather(city: str) -> str:
    """Get weather for a given city."""
    url = "https://api.openweathermap.org/data/2.5/weather"
    params = {"q": city, "appid": os.getenv("OPENWEATHERMAP_API_KEY"), "units": "metric"}
    try:
        response = requests.get(url, params=params)
        response.raise_for_status()
        data = response.json()
        return f"{data['weather'][0]['description']}, {data['main']['temp']}°C"
    except Exception:
        return f"Could not retrieve the weather for {city}."

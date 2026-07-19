# iAMTravel

A LangChain-based agent that retrieves weather and time information for cities using Google Gemini.

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate

pip install langchain
pip install python-dotenv
pip install langchain-google-genai
pip install langchain-google-community
pip install pyowm
pip install langchain-openai
pip install serpapi
pip install -U langgraph
```

## Usage

```bash
python main.py
```

This starts an interactive prompt. Ask about flights, best travel season/weather, or currency exchange. Special commands:
- `/exit` — quit
- `/default` — run a canned sample question

## Development Requirements

The keys required for this project can be managed from:

* Google API Keys are available at: https://aistudio.google.com/api-keys.
* For the OpenWeatherMap API Key, visit: https://home.openweathermap.org/api_keys.
* SERPER DEV: https://serper.dev/dashboard
* SERPER API: https://serpapi.com/manage-api-key

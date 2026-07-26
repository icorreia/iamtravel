# Ensure all the API keys are loaded into memory.
from dotenv import load_dotenv

load_dotenv()

import signal
import sys
import uuid
from datetime import date, timedelta

from iamengine.agents.supervisor import get_supervisor, invoke_supervisor

style = {'reset': '\033[0m', 'bold': '\033[1m', 'cyan': '\033[96m', 'yellow': '\033[93m', 'green': '\033[92m'}

# Global literals
EXIT_COMMAND = "/exit"
# The canned /default question is dated relative to today so it never goes stale. The return
# date derives from the outbound one, so the trip stays a week long whatever the lead time is.
# WARN: These dates are defined at the process start-up. They will become outdated if the process runs past midnight.
DEFAULT_OUTBOUND_DATE = date.today() + timedelta(weeks=4)
DEFAULT_RETURN_DATE = DEFAULT_OUTBOUND_DATE + timedelta(weeks=1)
DEFAULT_QUESTION = (
    f"What is the best round-trip flight from Lisbon to Hong Kong, "
    f"departing on {DEFAULT_OUTBOUND_DATE} and returning on {DEFAULT_RETURN_DATE}?"
)
USER_PROMPT = f"{style['bold']}{style['cyan']}You:{style['reset']} "
GOODBYE_MESSAGE = f" {style['bold']}{style['green']}Goodbye!{style['reset']}"


def goodbye_message():
    print(GOODBYE_MESSAGE)


def signal_handler(sig, frame):
    goodbye_message()
    return sys.exit(0)


def main():
    print(f"{style['bold']}{style['green']}Welcome to the iAMTravel Assistant!{style['reset']}")

    print("Ask me anything about places, attractions, or travel tips.\n")

    thread_id = str(uuid.uuid4())
    # `configurable.thread_id` keys the supervisor's InMemorySaver; the metadata
    # copy is what LangSmith reads to group a whole REPL session into one thread
    # instead of one disconnected trace per question.
    config = {"configurable": {"thread_id": thread_id}, "metadata": {"thread_id": thread_id}}
    supervisor = get_supervisor()

    ###############################################################################################
    # Run user interaction
    while (question := input(USER_PROMPT).strip()) != EXIT_COMMAND:
        # An empty line is a stray Enter, not a question. Sending it builds a
        # HumanMessage with no content, which the Gemini client drops before the
        # request; the model then answers nothing and there is no text to print.
        if not question:
            continue

        if question == "/default":
            question = DEFAULT_QUESTION
            print(f"You have selected the default request: {DEFAULT_QUESTION}")

        reply = invoke_supervisor(supervisor, config, question)
        print(f"{style['bold']}{style['yellow']}iAMTravel:{style['reset']} {reply}\n")

    goodbye_message()


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal_handler)
    main()

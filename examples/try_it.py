"""Try the router on the fictional example address book.

Show the prompt the model is sent (no AWS access needed):

    uv run python examples/try_it.py --show-prompt

Route the sample questions, or your own text (needs AWS credentials and a region for Bedrock):

    uv run --group examples python examples/try_it.py
    uv run --group examples python examples/try_it.py "To ask about the lifeboat crews."
"""

import argparse
import asyncio
import os
from pathlib import Path

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from enquiry_router import AddressBook, Enquiry, EnquiryRouter
from enquiry_router.deps import RouterDeps
from enquiry_router.prompts import render_instructions

DEFAULT_MODEL = "bedrock:eu.anthropic.claude-sonnet-5-5"
ADDRESS_BOOK = Path(__file__).parent / "address_book.json"

SAMPLES = [
    "To ask the Secretary of State what funding is available for dredging at small harbours.",
    "To ask the Secretary of State how many boat licences were issued for residential moorings last year.",
    "To ask the Secretary of State what steps he is taking to improve sea defences in coastal towns.",
    "To ask the Secretary of State what plans she has to reform the state pension.",
]


async def route_all(book: AddressBook, texts: list[str], model: str) -> None:
    router = EnquiryRouter(book, model)
    for number, text in enumerate(texts, start=1):
        result = await router.route(Enquiry(input_type="pq", reference=f"example-{number}", text=text))
        print(f"{text}\n  -> {result.team_slug or 'no match'}\n  {result.reasoning}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("text", nargs="*", help="Enquiry text to route. Defaults to some sample questions.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"pydantic-ai model (default: {DEFAULT_MODEL})")
    parser.add_argument(
        "--show-prompt", action="store_true", help="Print the instructions the model is sent, then stop."
    )
    args = parser.parse_args()

    book = AddressBook.model_validate_json(ADDRESS_BOOK.read_text())
    if args.show_prompt:
        print(render_instructions(RouterDeps(address_book=book)))
        return
    asyncio.run(route_all(book, args.text or SAMPLES, args.model))


if __name__ == "__main__":
    main()

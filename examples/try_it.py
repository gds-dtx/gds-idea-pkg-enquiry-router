"""Try the router on the fictional example address book.

Show the prompt the model is sent (no AWS access needed):

    uv run python examples/try_it.py --show-prompt

Route the sample questions, or your own text (needs AWS credentials for Bedrock):

    uv run python examples/try_it.py
    uv run python examples/try_it.py "To ask about the lifeboat crews."
"""

import argparse
import asyncio
import os
from pathlib import Path

# Must be set before pydantic-ai is imported, or the banner still prints.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from enquiry_router import AddressBook, Enquiry, EnquiryRouter, RouterConfig
from enquiry_router.deps import RouterDeps
from enquiry_router.prompts import render_instructions

ADDRESS_BOOK = Path(__file__).parent / "address_book.json"

SAMPLES = [
    "To ask the Secretary of State what funding is available for dredging at small harbours.",
    "To ask the Secretary of State how many boat licences were issued for residential moorings last year.",
    "To ask the Secretary of State what steps he is taking to improve sea defences in coastal towns.",
    "To ask the Secretary of State what plans she has to reform the state pension.",
]


async def route_all(book: AddressBook, texts: list[str], config: RouterConfig) -> None:
    router = EnquiryRouter(book, config)
    for number, text in enumerate(texts, start=1):
        result = await router.route(Enquiry(input_type="pq", reference=f"example-{number}", text=text))
        print(f"{text}\n  -> {result.team_slug or 'no match'}\n  {result.reasoning}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("text", nargs="*", help="Enquiry text to route. Defaults to some sample questions.")
    parser.add_argument("--model-id", help="Bedrock model ID (default: the package default).")
    parser.add_argument("--region", help="AWS region (default: the package default).")
    parser.add_argument(
        "--show-prompt", action="store_true", help="Print the instructions the model is sent, then stop."
    )
    args = parser.parse_args()

    book = AddressBook.model_validate_json(ADDRESS_BOOK.read_text())
    if args.show_prompt:
        print(render_instructions(RouterDeps(address_book=book)))
        return
    overrides = {"model_id": args.model_id, "region": args.region}
    config = RouterConfig(**{name: value for name, value in overrides.items() if value is not None})
    asyncio.run(route_all(book, args.text or SAMPLES, config))


if __name__ == "__main__":
    main()

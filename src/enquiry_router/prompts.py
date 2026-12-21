"""Text the routing model is given. Plain functions, so the prompt can be tested without a model."""

from enquiry_router.deps import RouterDeps
from enquiry_router.models import NO_MATCH, AddressBook, AddressBookEntry, Enquiry, InputType

_ENQUIRY_KINDS: dict[InputType, str] = {"pq": "parliamentary question"}


def render_entry(entry: AddressBookEntry) -> str:
    """One team as the model sees it. Optional fields are left out when empty."""
    lines = [f"## {entry.team} [{entry.team_slug}]"]
    if entry.hierarchy:
        lines.append(" > ".join(entry.hierarchy))
    lines.append(f"Handles: {entry.topics}")
    if entry.keywords:
        lines.append(f"Keywords: {', '.join(entry.keywords)}")
    if entry.not_covered:
        lines.append(f"Not covered here: {entry.not_covered}")
    return "\n".join(lines)


def render_address_book(address_book: AddressBook) -> str:
    """Every team, in the order they appear in the address book."""
    header = ["# Address book"]
    if address_book.organisation:
        header.append(f"Organisation: {address_book.organisation}")
    entries = [render_entry(entry) for entry in address_book.entries]
    return "\n\n".join(["\n".join(header), *entries])


def render_instructions(deps: RouterDeps) -> str:
    """The system prompt: the task, the rules and the address book."""
    kind = _ENQUIRY_KINDS[deps.input_type]
    return (
        "You route incoming enquiries to the team that should answer them.\n"
        "\n"
        f"The enquiry will be a {kind}. Use only the address book below.\n"
        "\n"
        "- Choose exactly one team and give its slug: the text in square brackets after the team name.\n"
        f"- If no team in the address book fits, give {NO_MATCH}. Do not pick a team that is only a loose fit.\n"
        "- Explain your choice in two or three sentences, referring to the team's topics.\n"
        "\n"
        f"{render_address_book(deps.address_book)}\n"
    )


def render_enquiry(enquiry: Enquiry) -> str:
    """The user prompt. The reference is deliberately left out."""
    kind = _ENQUIRY_KINDS[enquiry.input_type]
    return f"Route this {kind}:\n\n{enquiry.text}"

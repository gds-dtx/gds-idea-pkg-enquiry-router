"""Dependencies passed to the routing agent on every run."""

from dataclasses import dataclass

from enquiry_router.models import AddressBook


@dataclass(frozen=True)
class RouterDeps:
    """What the prompt is built from. The same for every type of enquiry."""

    address_book: AddressBook

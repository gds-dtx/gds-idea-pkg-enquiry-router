"""Dependencies passed to the routing agent on every run."""

from dataclasses import dataclass

from enquiry_router.models import AddressBook, InputType


@dataclass(frozen=True)
class RouterDeps:
    """What the prompt and output checks are built from."""

    address_book: AddressBook
    input_type: InputType

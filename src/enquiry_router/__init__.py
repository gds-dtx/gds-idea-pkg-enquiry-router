"""Route enquiries to the responsible team using an address book."""

from enquiry_router.config import RouterConfig
from enquiry_router.models import AddressBook, AddressBookEntry, Enquiry, RoutingResult
from enquiry_router.router import EnquiryRouter, RouterError
from enquiry_router.validation import Problem, ValidationResult, validate_address_book

__all__ = [
    "AddressBook",
    "AddressBookEntry",
    "Enquiry",
    "EnquiryRouter",
    "Problem",
    "RouterConfig",
    "RouterError",
    "RoutingResult",
    "ValidationResult",
    "validate_address_book",
]

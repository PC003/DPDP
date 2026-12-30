"""Shared label definitions. A finder receives position-preserving normalized text."""

import re
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, replace
from functools import partial
from types import MappingProxyType

from app.detectors.regex.aadhaar import find_aadhaar_candidates
from app.detectors.regex.bank_account import find_bank_account_candidates
from app.detectors.regex.credit_card import find_credit_card_candidates
from app.detectors.regex.email import find_email_candidates
from app.detectors.regex.gstin import find_gstin_candidates
from app.detectors.regex.ifsc import find_ifsc_candidates
from app.detectors.regex.otp import find_otp_candidates
from app.detectors.regex.pan import find_pan_candidates
from app.detectors.regex.passport import find_passport_candidates
from app.detectors.regex.phone import find_phone_candidates
from app.detectors.regex.upi import DEFAULT_UPI_HANDLES, find_upi_candidates
from app.detectors.regex.voter_id import find_voter_id_candidates
from app.models.entity import Entity


Finder = Callable[[str], list[Entity]]
ACTIONS = ("REDACT", "PRESERVE")


@dataclass(frozen=True, slots=True)
class EntitySpec:
    label: str
    priority: int
    finder: Finder | None = None
    default_action: str = "REDACT"
    configurable: bool = False
    context_role: bool = False
    presidio_name: str | None = None

    @property
    def mask(self) -> str:
        return f"[{self.label}]"

    def find(self, normalized: str) -> list[Entity]:
        if self.finder is None:
            return []
        matches = self.finder(normalized)
        for span in matches:
            if (span.type != self.label or type(span.start) is not int or type(span.end) is not int
                    or not 0 <= span.start < span.end <= len(normalized)):
                raise ValueError(f"Invalid span returned by {self.label} detector.")
        return matches


class EntityRegistry(Mapping[str, EntitySpec]):
    """Build a new registry for a new detector without changing other requests."""

    def __init__(self, *specs: EntitySpec):
        entries = {}
        names = set()
        for spec in specs:
            name = spec.presidio_name or spec.label
            if not all(re.fullmatch(r"[A-Z][A-Z0-9_]*", key) for key in (spec.label, name)):
                raise ValueError("Use uppercase entity names.")
            if spec.label in entries or name in names:
                raise ValueError(f"Duplicate entity or Presidio name for {spec.label}.")
            if type(spec.priority) is not int or spec.priority < 0 or spec.default_action not in ACTIONS:
                raise ValueError(f"Invalid metadata for {spec.label}.")
            if spec.finder is not None and not callable(spec.finder):
                raise ValueError("Detector must be callable.")
            names.add(name)
            entries[spec.label] = spec
        self._entries = MappingProxyType(entries)

    def __getitem__(self, label: str) -> EntitySpec:
        return self._entries[label]

    def __iter__(self) -> Iterator[str]:
        return iter(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def detectors(self) -> tuple[EntitySpec, ...]:
        return tuple(s for s in self.values() if s.finder is not None)

    @property
    def context_labels(self) -> tuple[str, ...]:
        return tuple(s.label for s in self.values() if s.context_role)

    def register(self, spec: EntitySpec) -> "EntityRegistry":
        return EntityRegistry(*self.values(), spec)

    def with_detector(self, label: str, finder: Finder) -> "EntityRegistry":
        if label not in self or not callable(finder):
            raise ValueError("Provide a registered label and callable detector.")
        return EntityRegistry(*(
            replace(s, finder=finder) if s.label == label else s for s in self.values()
        ))

    def with_handles(self, handles: Collection[str]) -> "EntityRegistry":
        if handles is DEFAULT_UPI_HANDLES or "UPI" not in self:
            return self
        return self.with_detector("UPI", partial(find_upi_candidates, allowed_handles=frozenset(handles)))


REGISTRY = EntityRegistry(
    EntitySpec("PHONE", 10, find_phone_candidates, context_role=True, presidio_name="PHONE_NUMBER"),
    EntitySpec("UPI", 100, partial(find_upi_candidates, allowed_handles=DEFAULT_UPI_HANDLES),
               presidio_name="UPI_ID"),
    EntitySpec("ORDER_ID", 2, default_action="PRESERVE", configurable=True, context_role=True),
    EntitySpec("TRANSACTION_ID", 3, default_action="PRESERVE", configurable=True, context_role=True),
    EntitySpec("AADHAAR", 50, find_aadhaar_candidates, presidio_name="IN_AADHAAR"),
    EntitySpec("PAN", 40, find_pan_candidates, presidio_name="IN_PAN"),
    EntitySpec("GSTIN", 60, find_gstin_candidates, configurable=True, presidio_name="IN_GSTIN"),
    EntitySpec("IFSC", 30, find_ifsc_candidates, default_action="PRESERVE",
               configurable=True, presidio_name="IN_IFSC"),
    EntitySpec("EMAIL", 90, find_email_candidates, presidio_name="EMAIL_ADDRESS"),
    # An explicit account cue outweighs a coincidental phone, Aadhaar or Luhn match.
    EntitySpec("BANK_ACCOUNT", 75, find_bank_account_candidates, context_role=True,
               presidio_name="IN_BANK_ACCOUNT"),
    EntitySpec("PASSPORT", 40, find_passport_candidates, presidio_name="IN_PASSPORT"),
    EntitySpec("VOTER_ID", 40, find_voter_id_candidates, presidio_name="IN_VOTER"),
    EntitySpec("CREDIT_CARD", 70, find_credit_card_candidates),
    EntitySpec("OTP", 5, find_otp_candidates, context_role=True),
)

"""Apply registered placeholders to resolved spans in the original message."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field

from app.detectors.regex.upi import DEFAULT_UPI_HANDLES
from app.models.entity import Entity
from app.policy import DEFAULT_POLICY, PrivacyPolicy
from app.services.detector import detect_entities
from app.services.privacy import decide_conversation, redaction_spans


@dataclass(frozen=True, slots=True)
class RedactionResult:
    """Count replacements per occurrence. Keep message content out of repr."""

    redacted_text: str = field(repr=False)
    counts: dict[str, int]

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def redact_entities(
    text: str, entities: Iterable[Entity], *, policy: PrivacyPolicy = DEFAULT_POLICY
) -> RedactionResult:
    """Apply sorted, non-overlapping spans measured in original Python characters.

    The same replacement policy can be used with detector output or reviewed
    dataset annotations. Reject invalid spans before returning any result.
    """
    parts = []
    counts = {s.label: 0 for s in policy.registry.detectors if policy.action_for(s.label) == "REDACT"}
    cursor = 0
    for entity in entities:
        start, end = entity.start, entity.end
        if type(start) is not int or type(end) is not int:
            raise ValueError("Entity offsets must be integers.")
        if not cursor <= start < end <= len(text):
            raise ValueError("Spans must be ordered, non-overlapping and within the message.")

        # Every slice uses the original text, so shorter masks never shift later offsets.
        parts.append(text[cursor:start])
        if policy.action_for(entity.type) == "REDACT":
            parts.append(policy.registry[entity.type].mask)
            counts[entity.type] = counts.get(entity.type, 0) + 1
        else:
            parts.append(text[start:end])
        cursor = end

    parts.append(text[cursor:])
    return RedactionResult(redacted_text="".join(parts), counts=counts)


def redact_conversation(
    texts: list[str], *, policy: PrivacyPolicy,
    allowed_handles: Collection[str] = DEFAULT_UPI_HANDLES,
) -> list[RedactionResult]:
    """Process all turns before releasing any of them to the gateway."""
    candidates = [
        (text, detect_entities(text, allowed_handles=allowed_handles, policy=policy))
        for text in texts
    ]
    turns = decide_conversation(candidates, policy)
    return [
        redact_entities(text, redaction_spans(decisions), policy=policy)
        for text, decisions in zip(texts, turns, strict=True)
    ]


def redact(
    text: str, *, allowed_handles: Collection[str] = DEFAULT_UPI_HANDLES,
    policy: PrivacyPolicy | None = None,
) -> RedactionResult:
    """Omitting the policy keeps the original format-only baseline."""
    if policy is not None:
        return redact_conversation([text], policy=policy, allowed_handles=allowed_handles)[0]
    entities = detect_entities(text, allowed_handles=allowed_handles)
    return redact_entities(text, entities)

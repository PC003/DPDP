"""Run registered finders on one normalized copy of the message."""

from collections.abc import Collection, Iterable

from app.detectors.regex.upi import DEFAULT_UPI_HANDLES
from app.models.entity import Entity
from app.policy import DEFAULT_POLICY, PrivacyPolicy
from app.preprocessing import normalize_for_detection


def resolve_overlaps(
    candidates: Iterable[Entity], *, policy: PrivacyPolicy = DEFAULT_POLICY
) -> list[Entity]:
    """Merge overlapping spans, keeping the highest-priority label in each group.

    Cover the full group so a partial overlap cannot expose either end.
    Adjacent spans share no characters and remain separate.
    """
    def rank(label: str):
        # A high-priority reference must never uncover a sensitive span.
        return policy.action_for(label) == "REDACT", policy.registry[label].priority, label

    resolved: list[Entity] = []
    for candidate in sorted(candidates, key=lambda item: item.start):
        if candidate.type not in policy.registry:
            raise ValueError(f"Unregistered candidate {candidate.type}.")
        if not resolved or candidate.start >= resolved[-1].end:
            resolved.append(candidate)
            continue

        previous = resolved[-1]
        label = max(previous.type, candidate.type, key=rank)
        resolved[-1] = Entity(
            type=label,
            start=previous.start,
            end=max(previous.end, candidate.end),
        )
    return resolved


def detect_entities(
    text: str, *, allowed_handles: Collection[str] = DEFAULT_UPI_HANDLES,
    policy: PrivacyPolicy = DEFAULT_POLICY,
) -> list[Entity]:
    """Return non-overlapping detections in reading order."""
    normalized = normalize_for_detection(text)
    registry = policy.registry.with_handles(allowed_handles)
    candidates = (span for spec in registry.detectors for span in spec.find(normalized))
    return resolve_overlaps(candidates, policy=policy)

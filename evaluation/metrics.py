"""Measure exact entity matches separately from the characters actually masked."""

from collections import Counter

from app.models.entity import Entity
from app.policy import DEFAULT_POLICY


TARGETS = tuple(DEFAULT_POLICY.masks)


def ratio(numerator: int, denominator: int) -> float | None:
    """An undefined rate should appear as missing, especially for small groups."""
    return numerator / denominator if denominator else None


def entity_metrics(counts: Counter) -> dict:
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    return {
        "support": tp + fn,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
    }


def positions(entities: set[Entity]) -> set[int]:
    return {i for entity in entities for i in range(entity.start, entity.end)}


def score_spans(expected: set[Entity], predicted: set[Entity], targets=TARGETS) -> dict[str, Counter]:
    """Exact matching includes type and both endpoints. Coverage ignores type."""
    common = expected & predicted
    extra = predicted - expected
    missed = expected - predicted
    scores = {}
    for label in targets:
        scores[label] = Counter(
            tp=sum(e.type == label for e in common),
            fp=sum(e.type == label for e in extra),
            fn=sum(e.type == label for e in missed),
        )

    return scores


def score_coverage(expected: set[Entity], masked: set[int]) -> Counter:
    """A partial mask counts as one exposed identifier, even if only one digit remains."""
    required = positions(expected)
    exposed = required - masked
    excess = masked - required
    uncovered = sum(
        not masked.issuperset(range(e.start, e.end)) for e in expected
    )
    return Counter(
        messages=1,
        targets=len(expected),
        exposed_targets=uncovered,
        exposed_characters=len(exposed),
        extra_masked_characters=len(excess),
        over_redacted_messages=int(bool(excess)),
    )


def summarize(counts: Counter, scores: dict[str, Counter]) -> dict:
    return {
        **counts,
        "exact_match_rate": ratio(counts["exact_messages"], counts["messages"]),
        "leakage_rate": ratio(counts["exposed_targets"], counts["targets"]),
        "over_redaction_rate": ratio(counts["over_redacted_messages"], counts["messages"]),
        "order_id_error_rate": ratio(counts["order_errors"], counts["orders"]),
        "masked_order_rate": ratio(counts["masked_orders"], counts["orders"]),
        "order_only_error_rate": ratio(counts["altered_order_only"], counts["order_only"]),
        "micro": entity_metrics(sum(scores.values(), Counter())),
        "entities": {label: entity_metrics(values) for label, values in scores.items()},
    }

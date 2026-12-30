"""Run the same redaction and scoring policy with any compatible detector."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict

from app.models.entity import Entity
from app.policy import DEFAULT_POLICY, PrivacyPolicy
from app.preprocessing import normalize_for_detection
from app.services.redactor import redact_entities
from evaluation.metrics import positions, score_coverage, score_spans, summarize


def _phone_copies(text: str, labels: list[Entity]) -> list[Entity]:
    """Find labeled references repeating a labeled phone, independently of predictions."""
    normalized = normalize_for_detection(text)
    phones = {
        "".join(c for c in normalized[e.start:e.end] if c.isdecimal())[-10:]
        for e in labels if e.type == "PHONE"
    }
    return [
        e for e in labels if e.type in {"ORDER_ID", "TRANSACTION_ID"}
        and e.end - e.start == 10 and normalized[e.start:e.end] in phones
    ]


def evaluate(
    rows: Iterable[dict], detector: Callable[[str], Iterable[Entity]], *,
    policy: PrivacyPolicy = DEFAULT_POLICY,
) -> dict:
    """Pass only original text to the detector. Require sorted, resolved spans."""
    totals = defaultdict(Counter)
    scores = defaultdict(lambda: defaultdict(Counter))
    families = defaultdict(list)
    errors = []
    targets = policy.masks
    active = {spec.label for spec in policy.registry.detectors}
    for row in rows:
        text = row["text"]
        labels = [Entity(**item) for item in row["entities"]]
        expected = {e for e in labels if e.type in targets}
        entities = list(detector(text))
        output = redact_entities(text, entities, policy=policy)
        predicted = {e for e in entities if e.type in targets}
        masked = positions(predicted)
        relevant = active | {e.type for e in expected | predicted}
        by_type = score_spans(expected, predicted, [k for k in targets if k in relevant])
        counts = score_coverage(expected, masked)
        reference = (redact_entities(text, labels, policy=policy).redacted_text
                     if policy.actions else row["expected_redacted_text"])
        exact = output.redacted_text == reference
        orders = [e for e in labels if e.type == "ORDER_ID"]
        copies = _phone_copies(text, labels)
        order_only = bool(orders) and len(orders) == len(labels)
        preserved_hits = [
            e.type for e in labels
            if e.type not in targets and not masked.isdisjoint(range(e.start, e.end))
        ]
        counts.update(
            exact_messages=int(exact),
            orders=len(orders),
            masked_orders=sum(not masked.isdisjoint(range(e.start, e.end)) for e in orders),
            order_errors=sum(e not in predicted for e in orders) if "ORDER_ID" in targets
                         else preserved_hits.count("ORDER_ID"),
            phone_copies=len(copies),
            visible_phone_copies=sum(masked.isdisjoint(range(e.start, e.end)) for e in copies),
            order_only=int(order_only),
            altered_order_only=int(order_only and not exact),
        )

        # Count a code-mixed message once, even when its tags occur in reverse order.
        language = " + ".join(sorted(row["languages"]))
        for group in ("overall", language):
            totals[group].update(counts)
            for label, values in by_type.items():
                scores[group][label].update(values)

        case = {"id": row["id"], "language": language, "exact": exact}
        families[row["template_id"]].append(case)
        if not exact or predicted != expected:
            errors.append({
                **case,
                "missed": [asdict(e) for e in labels if e in expected and e not in predicted],
                "extra": [asdict(e) for e in entities if e in predicted and e not in expected],
                "preserved_labels_hit": preserved_hits,
                "exposed_characters": counts["exposed_characters"],
                "extra_masked_characters": counts["extra_masked_characters"],
            })

    if not totals:
        raise ValueError("The selected dataset has no messages.")
    summaries = {key: summarize(values, scores[key]) for key, values in totals.items()}
    return {
        "overall": summaries.pop("overall"),
        "languages": dict(sorted(summaries.items())),
        "multilingual_families": {
            key: cases for key, cases in families.items()
            if len({case["language"] for case in cases}) > 1
        },
        "errors": errors,
    }

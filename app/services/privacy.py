"""Score V1 mask candidates and decide which reference exceptions to allow."""

from dataclasses import dataclass, replace

from app.detectors.context_rules import Prediction, classify_message
from app.models.entity import Entity
from app.policy import PrivacyPolicy
from app.preprocessing import normalize_for_detection
from app.services.detector import resolve_overlaps


@dataclass(frozen=True, slots=True)
class Scores:
    phone: int
    order_id: int
    transaction_id: int

    @property
    def reference(self) -> int:
        return max(self.order_id, self.transaction_id)


@dataclass(frozen=True, slots=True)
class Decision:
    """Only positions, rule metadata and the decision leave this service."""

    entity: Entity
    action: str
    reason: str
    context: Prediction | None
    scores: Scores | None


def score_phone_candidate(value: str, prediction: Prediction | None) -> Scores:
    """Score a normalized PHONE match. Count the strongest cue per role once."""
    points = {"PHONE": 0, "ORDER_ID": 0, "TRANSACTION_ID": 0}
    evidence = prediction.evidence if prediction else ()
    for cue in evidence:
        if cue.label not in points:
            continue  # Only score phone and reference roles.
        if cue.label == "PHONE":
            weight = 35 - 5 * cue.distance
        else:
            # A bare order word is weaker than an explicit ID phrase or UTR.
            bare_order = cue.label == "ORDER_ID" and " " not in cue.phrase
            weight = (80 if bare_order else 95) - 10 * cue.distance
        points[cue.label] = max(points[cue.label], weight)
    prefix = 20 if value.startswith(("+91", "(+91)")) else 0
    return Scores(40 + prefix + points["PHONE"], points["ORDER_ID"], points["TRANSACTION_ID"])


def _decide(
    entity: Entity, value: str, prediction: Prediction | None, policy: PrivacyPolicy
) -> Decision:
    if entity.type != "PHONE":
        action = policy.action_for(entity.type)
        reason = "upi" if entity.type == "UPI" else "entity_policy"
        return Decision(entity, action, reason, prediction, None)

    scores = score_phone_candidate(value, prediction)
    if len(value) != 10 or not value.isdecimal():
        reason = "formatted_phone"
    elif prediction is None:
        reason = "missing_context"
    elif prediction.predicted_label == "UNKNOWN":
        reason = prediction.reason
    elif prediction.predicted_label == "PHONE":
        reason = "phone_cue"
    elif (prediction.predicted_label not in {"ORDER_ID", "TRANSACTION_ID"}
          or prediction.predicted_label not in policy.registry):
        reason = "unsupported_role"
    elif policy.action_for(prediction.predicted_label) == "REDACT":
        return Decision(replace(entity, type=prediction.predicted_label), "REDACT",
                        "reference_policy", prediction, scores)
    elif scores.reference < policy.min_reference:
        reason = "weak_reference"
    elif scores.reference - scores.phone < policy.min_lead:
        reason = "small_lead"
    else:
        return Decision(entity, "PRESERVE", "strong_reference", prediction, scores)
    return Decision(entity, "REDACT", reason, prediction, scores)


def _mobile_key(value: str) -> str | None:
    """Compare mobile digits in memory, including numeric UPI usernames."""
    local = value.partition("@")[0]
    if local.startswith("(+91)"):
        local = local[5:]
    elif local.startswith("+91"):
        local = local[3:]
    local = local.replace("-", "").replace(" ", "")
    return local if len(local) == 10 and local.isdecimal() else None


def _local_decisions(
    text: str, entities: list[Entity], policy: PrivacyPolicy,
) -> tuple[str, list[Decision]]:
    """Keep context and offsets local to each message."""
    predictions = {(p.start, p.end): p for p in classify_message(text)}
    normalized = normalize_for_detection(text)
    # Include contextual references outside phone syntax (e.g. 12-digit UTRs)
    # only for profiles requesting a mask. Existing sensitive spans win overlaps.
    extra = [
        Entity(p.predicted_label, p.start, p.end)
        for p in predictions.values()
        if p.predicted_label in {"ORDER_ID", "TRANSACTION_ID"}
        and p.predicted_label in policy.registry
        and policy.action_for(p.predicted_label) == "REDACT"
    ]
    if extra:
        entities = resolve_overlaps([*entities, *extra], policy=policy)
    decisions = []
    for entity in entities:
        value = normalized[entity.start:entity.end]
        prediction = predictions.get((entity.start, entity.end))
        decisions.append(_decide(entity, value, prediction, policy))
    return normalized, decisions


def decide_conversation(
    messages: list[tuple[str, list[Entity]]], policy: PrivacyPolicy,
) -> list[list[Decision]]:
    """Share only protected mobile digits across turns in this request."""
    turns = [_local_decisions(text, entities, policy) for text, entities in messages]
    protected = set()
    for normalized, decisions in turns:
        for decision in decisions:
            span = decision.entity
            if decision.action == "REDACT":
                value = normalized[span.start:span.end]
                if key := _mobile_key(value):
                    protected.add(key)

    # An order can precede a phone with the same digits. Check after all decisions
    # so the result is independent of which occurrence appears first.
    for normalized, decisions in turns:
        for i, decision in enumerate(decisions):
            span = decision.entity
            if (decision.action == "PRESERVE" and span.type == "PHONE"
                    and normalized[span.start:span.end] in protected):
                decisions[i] = replace(decision, action="REDACT", reason="repeated_sensitive_value")
    return [decisions for _, decisions in turns]


def decide_masks(text: str, entities: list[Entity], policy: PrivacyPolicy) -> list[Decision]:
    return decide_conversation([(text, entities)], policy)[0]


def redaction_spans(decisions: list[Decision]) -> list[Entity]:
    """Only an explicit preserve action can remove a base detection."""
    return [d.entity for d in decisions if d.action != "PRESERVE"]

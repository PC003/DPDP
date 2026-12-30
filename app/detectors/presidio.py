"""Separate built-in and custom Presidio configurations for the V1 benchmark."""

from collections.abc import Collection
from importlib.metadata import version

from presidio_analyzer import AnalyzerEngine, LocalRecognizer, RecognizerRegistry
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import PhoneRecognizer

from app.detectors.context_rules import classify_message
from app.detectors.presidio_recognizers import RegistryRecognizer
from app.detectors.regex.upi import DEFAULT_UPI_HANDLES
from app.models.entity import Entity
from app.policy import DEFAULT_POLICY
from app.services.detector import resolve_overlaps
from app.services.privacy import Decision, PrivacyPolicy, decide_masks, redaction_spans


def _build_analyzer(*recognizers: LocalRecognizer) -> AnalyzerEngine:
    # 'en' selects the registry entries for every script. No NLP model is loaded.
    return AnalyzerEngine(
        registry=RecognizerRegistry(recognizers=list(recognizers)),
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": ""}]),
        default_score_threshold=0.0,
    )


class PresidioDetector:
    """Reuse one analyzer across the split, without any custom UPI rules."""

    def __init__(self) -> None:
        phone = PhoneRecognizer()
        self.analyzer = _build_analyzer(phone)
        self.description = (
            f"Presidio Analyzer {version('presidio-analyzer')} · "
            f"PhoneRecognizer with phonenumbers {version('phonenumbers')} · "
            f"regions {', '.join(phone.supported_regions)} · leniency {phone.leniency}. "
            "Original text, en registry, NoOpNlpEngine, score threshold 0. "
            "Only PHONE_NUMBER is enabled. UPI is unsupported in this configuration."
        )

    def __call__(self, text: str) -> list[Entity]:
        results = self.analyzer.analyze(
            text=text, language="en", entities=["PHONE_NUMBER"]
        )
        # Presidio can return results in confidence order. Restore reading order
        # and keep the original [start, end) offsets, even after emoji.
        return resolve_overlaps(
            Entity("PHONE", match.start, match.end)
            for match in results
            if match.entity_type == "PHONE_NUMBER"
        )


class CustomPresidioDetector:
    """Adapt the active registry, leaving the built-in baseline isolated."""

    def __init__(
        self, *, allowed_handles: Collection[str] = DEFAULT_UPI_HANDLES,
        policy: PrivacyPolicy = DEFAULT_POLICY,
    ) -> None:
        self.policy = policy
        registry = policy.registry.with_handles(allowed_handles)
        recognizers = [RegistryRecognizer(spec) for spec in registry.detectors]
        if not recognizers:
            raise ValueError("Custom Presidio requires at least one registered detector.")
        self.labels = {r.entity_name: r.spec.label for r in recognizers}
        self.analyzer = _build_analyzer(*recognizers)
        self.description = (
            f"Presidio Analyzer {version('presidio-analyzer')} · "
            f"Registered Unicode-aware rules for {', '.join(self.labels.values())}. "
            "Original text, en registry, NoOpNlpEngine, fixed rule score 0.5, threshold 0."
        )

    def __call__(self, text: str) -> list[Entity]:
        results = self.analyzer.analyze(
            text=text, language="en", entities=list(self.labels)
        )
        # Resolve by original position and label priority, independent of score order.
        return resolve_overlaps(
            (Entity(self.labels[m.entity_type], m.start, m.end) for m in results),
            policy=self.policy,
        )


class ContextualDetector:
    """Benchmark reference exclusions without changing the default V1 redactor."""

    description = (
        "Presidio Custom with multilingual rules. Only an exact reference prediction "
        "on a continuous ten-digit PHONE span can remove its mask. "
        "Unknown or conflicting evidence keeps the original mask."
    )

    def __init__(self) -> None:
        self.base = CustomPresidioDetector()

    def __call__(self, text: str) -> list[Entity]:
        references = {
            (p.start, p.end) for p in classify_message(text)
            if p.predicted_label in {"ORDER_ID", "TRANSACTION_ID"}
        }
        return [
            entity for entity in self.base(text)
            if not (
                entity.type == "PHONE"
                and (entity.start, entity.end) in references
                and entity.end - entity.start == 10
                and text[entity.start:entity.end].isdecimal()
            )
        ]


class PolicyDetector:
    """Start with every Presidio Custom mask, including Step 13's exclusions."""

    def __init__(self, policy: PrivacyPolicy = PrivacyPolicy()) -> None:
        self.base = CustomPresidioDetector(policy=policy)
        self.policy = policy
        self.description = (
            f"Presidio Custom with reference threshold {policy.min_reference}/100 "
            f"and minimum lead {policy.min_lead} points. "
            "Repeated protected values stay masked. Scores are heuristic."
        )

    def decisions(self, text: str) -> list[Decision]:
        return decide_masks(text, self.base(text), self.policy)

    def __call__(self, text: str) -> list[Entity]:
        return redaction_spans(self.decisions(text))

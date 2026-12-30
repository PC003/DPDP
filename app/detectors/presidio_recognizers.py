"""Expose each active registry finder through Presidio's LocalRecognizer API."""

from collections.abc import Collection

from presidio_analyzer import LocalRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts

from app.detectors.regex.upi import DEFAULT_UPI_HANDLES
from app.preprocessing import normalize_for_detection
from app.registry import REGISTRY, EntitySpec


class RegistryRecognizer(LocalRecognizer):
    """Translate one normalized finder into Presidio spans."""

    def __init__(self, spec: EntitySpec) -> None:
        if spec.finder is None:
            raise ValueError(f"No detector registered for {spec.label}.")
        self.spec = spec
        self.entity_name = spec.presidio_name or spec.label
        super().__init__(supported_entities=[self.entity_name], name=f"{spec.label}Recognizer")

    def load(self) -> None:
        """Finders are initialized when registered."""

    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        if self.entity_name not in entities:
            return []
        return [
            RecognizerResult(entity_type=self.entity_name, start=span.start, end=span.end, score=0.5)
            for span in self.spec.find(normalize_for_detection(text))
        ]


class IndianPhoneRecognizer(RegistryRecognizer):
    """Standalone Step 11 recognizer."""

    def __init__(self) -> None:
        super().__init__(REGISTRY["PHONE"])


class UpiIdRecognizer(RegistryRecognizer):
    """Standalone Step 11 recognizer with per-instance handle overrides."""

    def __init__(self, *, allowed_handles: Collection[str] = DEFAULT_UPI_HANDLES) -> None:
        super().__init__(REGISTRY.with_handles(allowed_handles)["UPI"])

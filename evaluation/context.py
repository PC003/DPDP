"""Measure classification separately from fallback masking."""

from dataclasses import asdict

from app.detectors.context_rules import classify_message
from app.registry import REGISTRY
from evaluation.metrics import ratio


def evaluate_context(rows: list[dict]) -> dict:
    """Score by occurrence. Record dictionary cues and offsets, never the message."""
    cases = []
    for row in rows:
        predictions = {(p.start, p.end): p for p in classify_message(row["text"])}
        expected = {
            (e["start"], e["end"]): e["type"]
            for e in row["entities"] if e["type"] in REGISTRY.context_labels
        }
        for span in sorted(expected.keys() | predictions.keys()):
            prediction = predictions.get(span)
            cases.append({
                "id": row["id"], "start": span[0], "end": span[1],
                "expected": expected.get(span),
                "predicted_label": prediction.predicted_label if prediction else None,
                "reason": prediction.reason if prediction else "missed",
                "evidence": [asdict(e) for e in prediction.evidence] if prediction else [],
            })

    labeled = [c for c in cases if c["expected"] is not None]
    decided = [c for c in labeled if c["predicted_label"] not in (None, "UNKNOWN")]
    correct = sum(c["predicted_label"] == c["expected"] for c in decided)
    return {
        "labeled": len(labeled), "decided": len(decided), "correct": correct,
        "unknown": sum(c["predicted_label"] == "UNKNOWN" for c in labeled),
        "missed": sum(c["predicted_label"] is None for c in labeled),
        "unmatched": len(cases) - len(labeled),
        "coverage": ratio(len(decided), len(labeled)),
        "accuracy_when_decided": ratio(correct, len(decided)),
        "cases": cases,
    }

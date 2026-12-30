"""Derive numeric context examples from the synthetic development split."""

import json
from collections import Counter

from jsonschema import Draft202012Validator

from app.preprocessing.context import DEFAULT_WINDOW, extract_contexts
from app.registry import REGISTRY
from tools.annotate import DATA, load_datasets
from tools.sync_schemas import CONTEXT, dataset_schema


DIRECTORY = DATA / "context"
LABELS = REGISTRY.context_labels


def build_examples(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """Join predictions to annotations only after constructing the features."""
    examples = []
    review = []
    schema = dataset_schema(CONTEXT)
    validator = Draft202012Validator(schema)
    for row in rows:
        contexts = extract_contexts(row["text"])
        labels = {
            (e["start"], e["end"]): e["type"]
            for e in row["entities"] if e["type"] in LABELS
        }
        for context in contexts:
            start, end = context.start, context.end
            label = labels.pop((start, end), None)
            if label is None:
                review.append(f"{row['id']} [{start}, {end}) unmatched candidate")
                continue
            example = {
                "message_id": row["id"],
                "template_id": row["template_id"],
                "languages": row["languages"],
                "split": "development",
                "start": start,
                "end": end,
                "window": DEFAULT_WINDOW,
                "features": {
                    "left": context.left,
                    "right": context.right,
                    "marked_text": context.marked_text,
                },
                "label": label,
            }
            validator.validate(example)
            examples.append(example)
        for start, end in labels:
            review.append(f"{row['id']} [{start}, {end}) missed annotation")
    return examples, review


def main() -> None:
    rows = load_datasets()["development"]
    examples, review = build_examples(rows)
    output = DIRECTORY / "development.jsonl"
    output.write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in examples), encoding="utf-8"
    )
    counts = Counter(e["label"] for e in examples)
    print(f"{len(rows)} development messages, {len(examples)} matched occurrences")
    print(" | ".join(f"{label} {counts[label]}" for label in LABELS))
    print(f"Review {len(review)} unmatched spans")
    for issue in review:
        print(issue)
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()

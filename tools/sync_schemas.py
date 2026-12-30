"""Keep the standalone dataset schemas usable outside the Python project."""

import argparse
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from app.registry import REGISTRY, EntityRegistry


DATA = Path(__file__).resolve().parents[1] / "datasets"
MESSAGE = DATA / "message.schema.json"
CONTEXT = DATA / "context" / "schema.json"


def dataset_schema(path: Path, registry: EntityRegistry = REGISTRY) -> dict:
    schema = json.loads(path.read_text(encoding="utf-8"))
    if path == MESSAGE:
        schema["properties"]["entities"]["items"]["properties"]["type"]["enum"] = list(registry)
    elif path == CONTEXT:
        schema["properties"]["label"]["enum"] = list(registry.context_labels)
    else:
        raise ValueError("Unknown dataset schema.")
    Draft202012Validator.check_schema(schema)
    return schema


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if a saved schema needs updating.")
    args = parser.parse_args()
    for path in (MESSAGE, CONTEXT):
        schema = dataset_schema(path)
        if json.loads(path.read_text(encoding="utf-8")) != schema:
            if args.check:
                parser.error(f"Run python -m tools.sync_schemas to update {path.name}")
            path.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Validated {path.relative_to(DATA)}")


if __name__ == "__main__":
    main()

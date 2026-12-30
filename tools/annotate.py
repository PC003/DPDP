"""Local editor for the V1 synthetic JSONL datasets."""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
if not __package__:  # Keep python tools/annotate.py working.
    sys.path.insert(0, str(ROOT))

from app.policy import DEFAULT_POLICY
from app.registry import REGISTRY
from tools.sync_schemas import MESSAGE, dataset_schema

DATA = ROOT / "datasets"
UI = ROOT / "tools" / "annotation"
ADDRESS = "127.0.0.1:8765"
SCHEMA = dataset_schema(MESSAGE)
validator = Draft202012Validator(SCHEMA)
write_lock = Lock()


def annotation_config():
    return {
        "labels": list(REGISTRY),
        "masks": DEFAULT_POLICY.masks,
        "manual": [s.label for s in REGISTRY.values() if not s.finder and not s.context_role],
    }


def check_record(row):
    error = next(validator.iter_errors(row), None)
    if error:
        raise ValueError(f"{error.json_path} — {error.message}")
    if not row["id"].startswith("MSG_"):
        raise ValueError("Use MSG_ identifiers for dataset records.")
    text = row["text"]
    cursor = 0
    output = []
    for entity in row["entities"]:
        start, end = entity["start"], entity["end"]
        if type(start) is not int or type(end) is not int:
            raise ValueError("Positions must be integers.")
        if not cursor <= start < end <= len(text):
            raise ValueError("Check span order, overlap and character positions.")
        value = text[start:end]
        if value != value.strip():
            raise ValueError("Exclude surrounding spaces from the selection.")
        output.append(text[cursor:start])
        label = entity["type"]
        output.append(REGISTRY[label].mask if DEFAULT_POLICY.action_for(label) == "REDACT" else value)
        cursor = end
    output.append(text[cursor:])
    if "".join(output) != row["expected_redacted_text"]:
        raise ValueError("Preview differs from the labels. Check the selected text.")


def load_datasets():
    datasets = {}
    ids = set()
    templates = {}
    for split in ("development", "evaluation"):
        rows = []
        path = DATA / f"{split}.jsonl"
        for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                check_record(row)
            except ValueError as error:
                raise ValueError(f"{path.name}, line {number} — {error}") from error
            if row["id"] in ids:
                raise ValueError("Duplicate message ID.")
            ids.add(row["id"])
            if templates.setdefault(row["template_id"], split) != split:
                raise ValueError("A template family cannot appear in both datasets.")
            rows.append(row)
        datasets[split] = rows
    return datasets


class EditConflict(Exception):
    """The browser started editing a different version of the record."""


def save_record(original, row):
    check_record(row)
    with write_lock:
        datasets = load_datasets()
        rows = datasets["development"]
        if original is None:
            if any(r["template_id"] == row["template_id"] for r in datasets["evaluation"]):
                raise ValueError("That template belongs to evaluation. Choose a different message family.")
            if any(r["id"] == row["id"] for group in datasets.values() for r in group):
                raise EditConflict("ID already taken. Reload the page before adding a message.")
            if any(r["text"] == row["text"] for group in datasets.values() for r in group):
                raise ValueError("This message already exists.")
            rows.append(row)
        else:
            index = next((i for i, r in enumerate(rows) if r["id"] == row["id"]), None)
            if index is None or rows[index] != original:
                raise EditConflict("Record changed or read-only. Reload before editing.")
            if any(row[key] != original[key] for key in ("id", "text", "template_id", "languages")):
                raise ValueError("Only labels can be edited on an existing message.")
            rows[index] = row

        # Replace the complete file only after every row has been written.
        with NamedTemporaryFile(dir=DATA, delete=False, mode="w", encoding="utf-8") as temp:
            temp_path = Path(temp.name)
            try:
                for record in rows:
                    temp.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                temp.flush()
                os.fsync(temp.fileno())
                os.replace(temp_path, DATA / "development.jsonl")
            finally:
                temp_path.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data, content_type="application/json"):
        if content_type == "application/json":
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != ADDRESS:
            return self.send_error(403)
        if self.path == "/entities":
            return self.reply(200, annotation_config())
        if self.path == "/records":
            try:
                data = load_datasets()
            except (ValueError, OSError) as error:
                return self.reply(400, {"error": str(error)})
            return self.reply(200, data)
        files = {
            "/": ("index.html", "text/html"),
            "/editor.js": ("editor.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
        }
        if self.path not in files:
            return self.send_error(404)
        name, content_type = files[self.path]
        self.reply(200, (UI / name).read_bytes(), content_type)

    def do_POST(self):
        if self.path != "/development" or self.headers.get("Host") != ADDRESS:
            return self.send_error(404)
        if self.headers.get("Origin") != "http://" + ADDRESS or self.headers.get_content_type() != "application/json":
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 256_000:
                raise ValueError("Invalid request size.")
            body = json.loads(self.rfile.read(size))
            save_record(body["original"], body["record"])
        except EditConflict as error:
            return self.reply(409, {"error": str(error)})
        except (ValueError, TypeError, KeyError) as error:
            return self.reply(400, {"error": str(error)})
        except OSError:
            return self.reply(500, {"error": "Could not save development.jsonl. Check file permissions and disk space."})
        self.reply(200, {"saved": True})


if __name__ == "__main__":
    datasets = load_datasets()
    host, port = ADDRESS.split(":")
    with ThreadingHTTPServer((host, int(port)), Handler) as server:
        print(f"Loaded {len(datasets['development'])} development and {len(datasets['evaluation'])} evaluation records.")
        print(f"Open http://{ADDRESS} in your browser. Press Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

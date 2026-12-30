"""Run the V1 benchmark with python -m evaluation."""

import argparse
import json
from dataclasses import asdict, replace
from pathlib import Path

from app.services.detector import detect_entities
from app.services.privacy import PrivacyPolicy, redaction_spans
from evaluation.context import evaluate_context
from evaluation.evaluator import evaluate
from evaluation.report import percentage, render_comparison, render_html
from tools.annotate import load_datasets


def write_report(base, report, html):
    base.with_suffix(".html").write_text(html, encoding="utf-8")
    base.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def evaluate_policy(rows, detector):
    """Save the exact decisions used for scoring without retaining the input text."""
    traces = []

    def detect(text):
        decisions = detector.decisions(text)
        traces.append(decisions)
        return redaction_spans(decisions)

    report = evaluate(rows, detect, policy=detector.policy)
    report["policy"] = {
        "thresholds": {"min_reference": detector.policy.min_reference, "min_lead": detector.policy.min_lead},
        "actions": {k: detector.policy.action_for(k) for k in detector.policy.registry},
        "decisions": [
            {"id": row["id"], **asdict(d)}
            for row, decisions in zip(rows, traces, strict=True) for d in decisions
        ],
    }
    return report


def print_summary(report):
    overall = report["overall"]
    print(f"{report['detector']} | {report['split']} | "
          f"{overall['exact_messages']}/{overall['messages']} exact messages")
    for label, metrics in overall["entities"].items():
        print(f"{label} | precision {percentage(metrics['precision'])} | "
              f"recall {percentage(metrics['recall'])} | F1 {percentage(metrics['f1'])}")
    print(f"Micro F1 {percentage(overall['micro']['f1'])} | "
          f"Exposed targets {overall['exposed_targets']}/{overall['targets']} | "
          f"Masked order IDs {overall['masked_orders']}/{overall['orders']} | "
          f"Visible phone copies {overall['visible_phone_copies']}/{overall['phone_copies']}")
    if context := report.get("context"):
        print(f"Context decisions {context['decided']}/{context['labeled']} | "
              f"Correct {context['correct']}/{context['decided']} | "
              f"Unknown {context['unknown']} | Missed {context['missed']} | "
              f"Unmatched {context['unmatched']}")


def main():
    parser = argparse.ArgumentParser(description="Benchmark DPDP Shield on synthetic UPI messages.")
    parser.add_argument("--split", choices=["development", "evaluation"], default="development")
    parser.add_argument(
        "--detector", choices=["regex", "presidio", "presidio-custom", "context", "policy", "all"],
        default="regex",
        help="Use all to generate a side-by-side comparison.",
    )
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--profile", default="payments", help="Name in config/policies.json")
    parser.add_argument("--min-reference", type=int, help="Minimum reference points for policy")
    parser.add_argument("--min-lead", type=int, help="Minimum lead over phone points for policy")
    args = parser.parse_args()
    overrides = {k: v for k, v in vars(args).items()
                 if k in {"min_reference", "min_lead"} and v is not None}
    if (overrides or args.profile != "payments") and args.detector not in ("policy", "all"):
        parser.error("Profiles and thresholds require --detector policy or all.")
    try:
        policy = replace(PrivacyPolicy.from_profile(args.profile), **overrides)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if args.output_dir is None:
        args.output_dir = Path("evaluation/reports")
        if args.profile != "payments":
            args.output_dir /= args.profile
    rows = load_datasets()[args.split]
    detectors = {}
    if args.detector in ("regex", "all"):
        detectors["regex-v1"] = (
            "Regex V1", detect_entities,
            "Unicode normalization, Indian mobile numbers, UPI handles including @demo, "
            "Aadhaar checksum, PAN, GSTIN and IFSC formats, dotted emails, bank account cues, "
            "Indian passport and voter ID patterns, Luhn card checks and multilingual OTP cues.",
        )
    if args.detector != "regex":
        # Keep the original regex-only command independent of Presidio imports.
        from app.detectors.presidio import (
            ContextualDetector, CustomPresidioDetector, PolicyDetector, PresidioDetector,
        )

        if args.detector in ("presidio", "all"):
            presidio = PresidioDetector()
            detectors["presidio"] = ("Presidio", presidio, presidio.description)
        if args.detector in ("presidio-custom", "all"):
            custom = CustomPresidioDetector()
            detectors["presidio-custom"] = ("Presidio Custom", custom, custom.description)
        if args.detector in ("context", "all"):
            contextual = ContextualDetector()
            detectors["context"] = ("Context rules", contextual, contextual.description)
        if args.detector in ("policy", "all"):
            scored = PolicyDetector(policy)
            detectors["policy"] = ("Privacy policy", scored, scored.description)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    comparison = {"split": args.split, "profile": args.profile, "detectors": {}}
    for slug, (name, detect, description) in detectors.items():
        metrics = (evaluate_policy(rows, detect) if slug == "policy"
                   else evaluate(rows, detect, policy=policy))
        report = {"detector": name, "description": description, "split": args.split,
                  "profile": args.profile, **metrics}
        if slug == "context":
            report["context"] = evaluate_context(rows)
        base = args.output_dir / f"{slug}-{args.split}"
        write_report(base, report, render_html(report))
        print_summary(report)
        comparison["detectors"][name] = {
            "description": description, "details": base.with_suffix(".html").name,
            "overall": report["overall"], "languages": report["languages"],
            "extra_phone_ids": [
                error["id"] for error in report["errors"]
                if any(span["type"] == "PHONE" for span in error["extra"])
            ],
        }

    if args.detector == "all":
        base = args.output_dir / f"comparison-{args.split}"
        write_report(base, comparison, render_comparison(comparison))
        print(f"Comparison in {base.with_suffix('.html')}")
    print(f"Reports in {args.output_dir}")


if __name__ == "__main__":
    main()

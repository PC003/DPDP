"""Render a self-contained benchmark report without message text."""

from html import escape


def percentage(rate):
    return "—" if rate is None else f"{rate:.1%}"


def table(headers, rows):
    heading = "".join(f"<th>{escape(header)}</th>" for header in headers)
    body = []
    for row in rows:
        cells = "".join(f"<td>{escape(str(value))}</td>" for value in row)
        body.append(f"<tr>{cells}</tr>")
    return f"<div><table><thead><tr>{heading}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"


def describe(spans):
    return ", ".join(f"{e['type']} [{e['start']}, {e['end']})" for e in spans) or "—"


def context_section(metrics):
    rows = []
    for case in metrics["cases"]:
        cues = ", ".join(
            f"{e['phrase']} ({e['direction']}, {e['distance']})"
            for e in case["evidence"]
        )
        rows.append((
            case["id"], f"[{case['start']}, {case['end']})", case["expected"] or "—",
            case["predicted_label"] or "—", case["reason"], cues or "—",
        ))
    return f"""<h2>How often did the context rules decide?</h2>
<p>The rules classified {metrics['decided']} of {metrics['labeled']} labeled numbers
({percentage(metrics['coverage'])}). {metrics['correct']} decisions were correct.
The classifier abstained on {metrics['unknown']}, missed {metrics['missed']} spans
and found {metrics['unmatched']} unmatched candidates.</p>
<p>UNKNOWN keeps the existing mask. Each cue shows its side and the number of words
between it and the target. Zero means adjacent.</p>
{table(["Message", "Span", "Expected", "Predicted", "Reason", "Rule evidence"], rows)}"""


def policy_section(policy):
    rows = []
    for decision in policy["decisions"]:
        entity = decision["entity"]
        scores = decision["scores"]
        context = decision["context"]
        points = [scores[k] for k in ("phone", "order_id", "transaction_id")] if scores else ["—"] * 3
        cues = ", ".join(
            f"{e['phrase']} ({e['direction']}, {e['distance']})"
            for e in context["evidence"]
        ) if context else ""
        rows.append((
            decision["id"], describe([entity]), *points, decision["action"],
            decision["reason"], cues or "—",
        ))
    return f"""<h2>Why was each mask kept or removed?</h2>
<p>Points are rule weights on a 0–100 scale. The three columns are independent.
UPI, Aadhaar, PAN, email, bank account, passport, voter ID, card and OTP masks are mandatory.
A reference must reach {policy['thresholds']['min_reference']} points
and lead the phone score by {policy['thresholds']['min_lead']} or more.
Conflicts, formatted phones and repeated protected values keep their masks.</p>
<p>Rows include Presidio Custom detections and any reference masks required by the profile.
Cues show the side and distance in words.
The JSON report includes each cue and the original offsets.</p>
{table(["Message", "Base span", "Phone", "Order", "Txn", "Action", "Reason", "Cues"], rows)}"""


def copy_summary(overall):
    if not overall["phone_copies"]:
        return ""
    return (f"<p>{overall['visible_phone_copies']} of {overall['phone_copies']} references "
            "that repeat a labeled phone number stayed fully visible. "
            "This check is separate from exposure at the labeled phone span.</p>")


def render_html(report):
    overall = report["overall"]
    title = escape(f"{report['detector']} · {report['split'].capitalize()}")
    cards = [
        ("Exact messages", "exact_messages", "messages", "exact_match_rate"),
        ("Exposed identifiers", "exposed_targets", "targets", "leakage_rate"),
        ("Over-redacted messages", "over_redacted_messages", "messages", "over_redaction_rate"),
        ("Order IDs masked", "masked_orders", "orders", "masked_order_rate"),
    ]
    summary = "".join(
        f"<section>{label}<strong>{overall[num]} / {overall[den]}</strong>{percentage(overall[rate])}</section>"
        for label, num, den, rate in cards
    )
    metrics = {**overall["entities"], "Micro average": overall["micro"]}
    identifiers = table(
        ["Identifier", "Labeled", "TP", "FP", "FN", "Precision", "Recall", "F1"],
        [(key, m["support"], m["tp"], m["fp"], m["fn"], percentage(m["precision"]),
          percentage(m["recall"]), percentage(m["f1"])) for key, m in metrics.items()],
    )
    labels = list(overall["entities"])
    languages = table(
        ["Language and script", "Exact messages", "Exposed targets", "Over-redacted",
         *[f"{label} F1" for label in labels]],
        [(key, f"{m['exact_messages']} / {m['messages']}", f"{m['exposed_targets']} / {m['targets']}",
          m["over_redacted_messages"], *[percentage(m["entities"].get(label, {}).get("f1"))
                                        for label in labels]) for key, m in report["languages"].items()],
    )
    errors = table(
        ["Message", "Language and script", "Missed span", "Extra span", "Reference hit", "Exposed characters"],
        [(e["id"], e["language"], describe(e["missed"]), describe(e["extra"]),
          ", ".join(e["preserved_labels_hit"]) or "—", e["exposed_characters"]) for e in report["errors"]],
    ) if report["errors"] else "<p>All spans and redacted messages matched.</p>"
    families = report["multilingual_families"]
    cases = table(
        ["Shared scenario", "Exact output", "Different output"],
        [(name, ", ".join(c["id"] for c in group if c["exact"]) or "—",
          ", ".join(c["id"] for c in group if not c["exact"]) or "—")
         for name, group in families.items()],
    ) if families else "<p>No shared scenarios in this split.</p>"
    description = escape(report.get("description", ""))
    return page(title, f"""
<h1>Multilingual UPI redaction</h1>
<p>Synthetic messages · AI-generated reference labels · {overall['messages']} messages ·
Profile {escape(report.get('profile', 'payments'))}</p>
<p>{description}</p>
<main>{summary}</main>
<p>An identifier counts as exposed if any labeled character stays visible.
Over-redaction counts messages where a mask covers text outside the target spans.</p>
{copy_summary(overall)}
<h2>Identifier detection</h2>
<p>A match requires the correct label and both character positions. The micro average pools all spans.</p>
{identifiers}
{context_section(report["context"]) if "context" in report else ""}
{policy_section(report["policy"]) if "policy" in report else ""}
<h2>Language breakdown</h2>
<p>Each message belongs to one combination of language tags. A dash indicates an undefined rate.
Small groups and differences in message formats limit comparisons across languages.</p>
{languages}
<h2>Errors to review</h2>
<p>Search by ID in the annotation workspace. Offsets count Python characters and exclude the end position.
The output differed from the profile on {overall['altered_order_only']} of {overall['order_only']} order-only messages.</p>
{errors}
<h2>Shared scenarios across languages</h2>
<p>Compare messages in the same template family. One scenario can vary in both script and number format.</p>
{cases}
""")


def render_comparison(comparison):
    detectors = comparison["detectors"]
    title = escape(f"Detector comparison · {comparison['split'].capitalize()}")
    first = next(iter(detectors.values()))
    summary, scores, links = [], [], []
    for name, report in detectors.items():
        m = report["overall"]
        summary.append((
            name, f"{m['exact_messages']} / {m['messages']}", percentage(m["micro"]["f1"]),
            f"{m['exposed_targets']} / {m['targets']}", m["over_redacted_messages"],
            f"{m['masked_orders']} / {m['orders']}",
            f"{m['visible_phone_copies']} / {m['phone_copies']}",
        ))
        for label, s in m["entities"].items():
            scores.append((label, name, s["support"], s["tp"], s["fp"], s["fn"],
                           percentage(s["precision"]), percentage(s["recall"]), percentage(s["f1"])))
        links.append(
            f'<p><a href="{escape(report["details"])}">{escape(name)} error report</a><br>'
            f'{escape(report["description"])}</p>'
        )
    outcomes = table(
        ["Detector", "Exact", "Micro F1", "Exposed spans", "Over-redacted", "Masked orders", "Visible phone copies"],
        summary,
    )
    entities = table(
        ["Target", "Detector", "Labeled", "TP", "FP", "FN", "Precision", "Recall", "F1"],
        sorted(scores),
    )
    languages = table(
        ["Language and script", "Messages", "Phones", *[f"{name} phone F1" for name in detectors]],
        [(key, m["messages"], m["entities"].get("PHONE", {}).get("support", 0),
          *[percentage(r["languages"][key]["entities"].get("PHONE", {}).get("f1"))
            for r in detectors.values()])
         for key, m in first["languages"].items()],
    )
    extra = table(
        ["Detector", "Message IDs with extra phone predictions"],
        [(name, ", ".join(r["extra_phone_ids"]) or "—") for name, r in detectors.items()],
    )
    return page(title, f"""
<h1>Multilingual detector comparison</h1>
<p>{first['overall']['messages']} synthetic messages · AI-generated labels ·
Profile {escape(comparison['profile'])}</p>
<h2>Identifier coverage</h2>
<p>The built-in Presidio baseline only checks phones. Presidio Custom uses the Regex V1 rules.
Context rules check order and transaction references. The privacy policy also scores the evidence
and checks for repeated values. A dash marks an undefined rate.</p>
{entities}
<h2>What reached the redacted output?</h2>
<p>Micro F1 pools all target labels. An ID counts as exposed even when only part of it remains visible.
The profile determines which references to mask. Visible phone copies count fully visible ten-digit references
that repeat a labeled phone in the same message, even if the phone span itself was masked.</p>
{outcomes}
<h2>Which messages triggered false phone matches?</h2>
<p>Search these IDs in the annotation workspace. Each message appears once per detector.</p>
{extra}
<h2>Phone detection by language</h2>
<p>Each row groups messages by their full set of language tags. Small groups and different phone
formats make these results exploratory.</p>
{languages}
<h2>Configuration and errors</h2>
{''.join(links)}
""")


def page(title, content):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DPDP Shield · {title}</title>
<style>
* {{box-sizing:border-box}}
body {{margin:auto;max-width:1120px;padding:36px 4%;background:#f6f8f8;color:#193637;
       font:15px/1.55 system-ui,sans-serif;font-variant-numeric:tabular-nums}}
header {{display:flex;justify-content:space-between;gap:12px;color:#11645b;font-weight:650}}
h1,h2 {{letter-spacing:-.03em;margin:1.2em 0 .35em;line-height:1.2}}
h1 {{font-size:clamp(28px,4vw,40px);margin-top:.7em}}
p {{color:#4f6769;margin:6px 0 16px;max-width:85ch}}
a {{color:#105d56;font-weight:650}}
main {{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}
section,div {{background:white;border:1px solid #d6e2e2;border-radius:12px;overflow:auto}}
section {{padding:16px;font-size:14px;color:#4f6769}}
section:first-child {{background:#105d56;color:white}}
strong {{display:block;font-size:27px;letter-spacing:-.03em;color:#173f3a}}
section:first-child strong {{color:white}}
table {{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap;font-size:14px}}
td,th {{padding:10px 14px;border-bottom:1px solid #e4eceb}}
th {{background:#e6f1ee;color:#295d57;font-size:13px}}
td:first-child,th:first-child {{text-align:left;font-weight:600}}
tr:last-child td {{border:0}}
tbody tr:hover {{background:#f3faf7}}
@media(max-width:760px) {{main {{grid-template-columns:1fr 1fr}} section {{padding:12px}}}}
</style></head><body>
<header><span>DPDP Shield</span><span>{title}</span></header>
{content}
</body></html>"""

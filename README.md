# DPDP Shield

V1 detects phone numbers, UPI IDs, Aadhaar numbers, PANs, GSTINs, IFSCs, emails,
bank account numbers, Indian passport numbers, voter IDs, card numbers and OTPs
in synthetic multilingual payment-support messages.
Start with the [labeling guide](datasets/labeling_guidelines.md) and review the
[worked examples](datasets/examples.jsonl) against the [message schema](datasets/message.schema.json).

## Local setup

From the project root, use [uv](https://docs.astral.sh/uv/) to create or refresh
the local environment using the versions recorded in `uv.lock`.

```sh
uv sync --locked
source .venv/bin/activate
python --version
python -m pytest --version
```

Run `deactivate` to leave the environment. In an editor, select
`.venv/bin/python` as the project interpreter.

## Run the privacy gateway

From the project root, start the gateway and its in-process mock with one command.

```sh
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open the [interactive demo](http://127.0.0.1:8000/), [API docs](http://127.0.0.1:8000/docs)
or [health check](http://127.0.0.1:8000/health). Choose **Payments policy** and
click **Send to mock**. Repeat with **Strict policy**. The sample order ID
changes to `[ORDER_ID]` under strict. The phone and UPI are masked in both.
The [annotation workspace](http://127.0.0.1:8765/) runs separately.

Use synthetic data only. Detectors can miss identifiers. The single-message demo returns
the processed message for inspection, so any missed text is also visible to
the caller and the mock. See [Step 21](#step-21--trace-a-gateway-request)
for the request flow and [Step 22](#step-22--use-the-openai-python-sdk) for the SDK proxy.
To enable protected audit management, follow [Step 23C](#step-23c--review-and-delete-audit-events)
before starting the server.

## Review or add labels

Run `.venv/bin/python tools/annotate.py` from the project root and open
[the annotation workspace](http://127.0.0.1:8765). Stop it with Ctrl+C in the same terminal.
The local server validates both JSONL files on startup and uses the existing schema when saving.

1. In **Development**, search for `MSG_030`. The same digits represent an order ID and a phone.
2. Click **Clear labels** to practice. Select the first number and choose **ORDER_ID**.
   Select the second number and choose **PHONE**. Only the second number should be masked.
3. Check the highlighted text, the Python offsets and the preview. Change a type in the dropdown.
   To fix a boundary, click **×** next to that span and select it again.
4. **Reset** restores the saved labels. **Save labels** writes changes to
   [development.jsonl](datasets/development.jsonl). It is enabled only for a new or changed record.
5. To add a synthetic message, click **New message**, enter the text, comma-separated language
   tags and a template family, then choose **Start labeling**. The tool assigns the next ID.
   Review the text before saving. Saved messages allow label corrections only.

You can save an empty annotation list for a message with no relevant identifiers.
The preview follows the labels you choose. Detector performance will be measured separately.
The **Evaluation** tab is read-only. Reserve those examples for scoring after tuning.

## Run the multilingual benchmark

From the project root, run `.venv/bin/python -m evaluation` and open the
[development report](evaluation/reports/regex-v1-development.html).
The [JSON results](evaluation/reports/regex-v1-development.json) contain the counts,
rates, language groups, shared scenarios and message IDs for error review.
The command validates both files for duplicate IDs and shared templates, then scores
only the selected split. Use `--split evaluation` for the final held-out run.

- **Exact detection** requires the same type, start and end. Micro F1 pools the
  true positives, false positives and false negatives across all scored entity types.
- **Exposure** counts labeled identifiers with any original character left uncovered.
  **Over-redaction** counts messages with any masked character outside a target.
  A wrong label can therefore count as a detection error while covering the whole span.
- **Order ID errors** count individual references touched by a mask. The order-only
  rate counts altered messages containing only order labels. Undefined rates use JSON
  `null` and appear as a dash in the report.
- **Language groups** use the full set of language and script tags. Compare shared
  scenarios carefully. For example, `MSG_004` and `MSG_034` vary in both language
  and order format. The regression suite swaps the two formats across languages.

To compare a new detector, pass it to `evaluation.evaluator.evaluate(rows, detector)`.
It receives the original text and returns sorted, non-overlapping `Entity` spans
in Python character offsets. The evaluator applies the shared V1 redaction policy.
Run `.venv/bin/python -m pytest -q` to check the pipeline and metric edge cases.

## Step 10 · Compare Regex V1 with Presidio

The development dependencies include Presidio Analyzer. After `uv sync --locked`,
run the comparison locally. No model download or external AI service is required.

```sh
.venv/bin/python -m evaluation --detector all
```

Open the [comparison](evaluation/reports/comparison-development.html) or its
[JSON data](evaluation/reports/comparison-development.json). Use `--detector presidio`
for the [Presidio report](evaluation/reports/presidio-development.html) alone.
Omit the flag to run Regex V1 alone. Keep the evaluation split reserved until tuning ends.

### Follow one message through the code

1. [The benchmark command](evaluation/__main__.py) loads the selected rows once.
   Each detector receives the original message string. Language tags and labels
   are available to the evaluator only.
2. [PresidioDetector](app/detectors/presidio.py) creates one `AnalyzerEngine`
   for the run. Its registry contains the built-in `PhoneRecognizer` with its
   default regions, including India. It uses the `phonenumbers` library.
   The `en` setting selects a registry entry across all scripts. `NoOpNlpEngine`
   skips linguistic analysis, so context words in the text cannot boost scores.
   The threshold is zero. This setup measures the phone recognizer in isolation.
3. Calling the detector maps `PHONE_NUMBER` to `PHONE` and preserves the
   original start and exclusive end. [Overlap resolution](app/services/detector.py)
   puts results in reading order. Regex V1 performs its own Unicode normalization
   and checks a UPI handle allowlist. The built-in Presidio baseline receives no custom UPI rules.
4. [The evaluator](evaluation/evaluator.py) applies the same redactor and
   [metrics](evaluation/metrics.py) to both. Compare PHONE F1 for their common
   task. Micro F1 measures total coverage of the two-label policy. With no UPI
   predictions, UPI precision is undefined and every labeled UPI is a false negative.
5. [The reports](evaluation/report.py) show language groups and error IDs.
   Look up these development cases in the local annotation workspace.

| Message | What to check |
| --- | --- |
| `MSG_029` | Presidio masks the digits of a numeric UPI as `[PHONE]@demo`. This produces one extra phone, one missed UPI and one partially exposed identifier. |
| `MSG_030` | Both detectors mask identical digits in two places. Only the phone should be masked. The order ID should remain visible. |
| `MSG_032` | Presidio treats a transaction reference as a phone. Check the original offsets and the preserved label in the error report. |

The 35 development messages use AI-generated labels. All 18 UPI examples share
the synthetic `@demo` suffix, ignoring case, and Regex V1 explicitly allows it.
These scores describe the current examples. They cannot establish performance
on unseen handles, languages or real support traffic. See the
[Presidio supported entities](https://presidio.dataprivacystack.org/supported_entities/)
for the broader set of available recognizers.

## Step 11 · Custom Presidio recognizers

Run the custom configuration alone or compare all detectors on the development split.

```sh
.venv/bin/python -m evaluation --detector presidio-custom
.venv/bin/python -m evaluation --detector all
.venv/bin/python -m pytest -q tests/test_presidio.py
```

Open the [custom report](evaluation/reports/presidio-custom-development.html) and
the [detector comparison](evaluation/reports/comparison-development.html).
The original `--detector presidio` remains the built-in phone-only baseline.

### Trace the character positions

Run this example in Python from the project root.

```python
from app.detectors.presidio import CustomPresidioDetector
from app.preprocessing import normalize_for_detection
from app.services.redactor import redact_entities

text = "📱 कॉल ＋९१ ९८७६५‑४३२१०, UPI ｒａｖｉ．７＠ＤＥＭＯ।"
detector = CustomPresidioDetector()
print(normalize_for_detection(text))  # 📱 कॉल +91 98765-43210, UPI ravi.7@DEMO।
spans = detector(text)
print([(s.type, s.start, s.end) for s in spans])  # [('PHONE', 6, 21), ('UPI', 27, 38)]
print(redact_entities(text, spans).redacted_text)  # 📱 कॉल [PHONE], UPI [UPI]।
```

1. [CustomPresidioDetector](app/detectors/presidio.py) creates a separate Presidio
   registry from the active Step 15 finders. The built-in phone matcher cannot
   contribute extra predictions to this run.
2. [RegistryRecognizer](app/detectors/presidio_recognizers.py) implements Presidio's
   `LocalRecognizer` interface. Its `analyze()` checks the requested entity type
   and runs the registered finder on normalized input.
3. Each recognizer can run independently on raw text, so both run the
   [normalizer](app/preprocessing/normalizer.py) when both are selected. Each input
   character produces one output character. For example, `text[27:38]` still selects
   the full original UPI address. The printed normalization above is just for inspection.
4. Each match becomes a `RecognizerResult` with a fixed score of 0.5. This is an
   uncalibrated rule score. The analyzer uses a zero threshold. The adapter maps
   `PHONE_NUMBER` to `PHONE` and `UPI_ID` to `UPI`, then merges overlaps with UPI
   priority. The redactor applies those spans to the original message.
5. Compare predictions with Regex V1. Both use identical rules, so agreement tests
   the integration. Context remains a separate task. For example, both still mask
   the order ID in `MSG_030`. The [tests](tests/test_presidio.py) also cover numeric
   UPI addresses, custom handle lists, email domains and mixed scripts.

To replace the default handle list for one detector, pass
`CustomPresidioDetector(allowed_handles={"demo", "trial"})`. Matching is
case-insensitive. A handle match identifies a candidate and cannot verify account
registration or distinguish a single-label email with the same suffix.

## Step 12 · Build target-specific context examples

Run these commands from the project root after editing development labels.

```sh
.venv/bin/python -m tools.build_context_dataset
.venv/bin/python -m pytest -q tests/test_context.py
```

The builder regenerates [context/development.jsonl](datasets/context/development.jsonl)
from the development messages. The existing dataset loader validates both splits.
Only development messages reach the extractor. No model is trained and the V1
redaction policy stays unchanged.

To inspect a message without supplying any labels, run this in Python.

```python
from app.preprocessing.context import extract_contexts

for item in extract_contexts("📦 Order ९८७६५४३२१०, call ९८७६५४३२१०."):
    print(item.start, item.end, item.marked_text)
```

```text
8 18 📦 Order [TARGET], call [OTHER_NUMBER].
25 35 📦 Order [OTHER_NUMBER], call [TARGET].
```

Read the [context dataset guide](datasets/context/README.md) for the label
policy and split strategy. Review the [extractor](app/preprocessing/context.py),
then the [builder](tools/build_context_dataset.py) that attaches the labels.
Look up `MSG_030` in the annotation workspace to compare the two roles of
the same number in a Hindi and English message.

## Step 13 · Classify numeric identifiers with multilingual rules

Run the context benchmark alone, compare all detectors, or run the focused tests.
The default `redact()` and regex-only benchmark keep their original behavior.

```sh
.venv/bin/python -m evaluation --detector context
.venv/bin/python -m evaluation --detector all
.venv/bin/python -m pytest -q tests/test_context_rules.py
```

Open the [context report](evaluation/reports/context-development.html) to review
every decision and the [comparison](evaluation/reports/comparison-development.html)
to check the effect on redaction. The [JSON report](evaluation/reports/context-development.json)
includes a `context` section with coverage, accuracy on decided examples and evidence.

### Follow the same digits through two decisions

```python
from app.detectors.context_rules import classify_message
from app.detectors.presidio import ContextualDetector
from app.services.redactor import redact_entities

text = "📦 Order ९८७६५४३२१०, call ९८७६५४३२१०."
for decision in classify_message(text):
    print(decision.start, decision.predicted_label, decision.evidence)

detector = ContextualDetector()
print(redact_entities(text, detector(text)).redacted_text)
# 📦 Order ९८७६५४३२१०, call [PHONE].
```

1. [The classifier](app/detectors/context_rules.py) uses Step 12 to create one
   masked context per occurrence. It receives only the message. It can also take
   an individual `TargetContext` through `classify_context()`.
2. Keep the closest clause on either side. A neighboring marker, comma, semicolon
   or vertical bar ends the search. Normalize case and Unicode composition for
   matching, preserving Indic combining marks. The original offsets stay unchanged.
3. Match complete words and phrases from English, romanized Hindi and Marathi,
   Devanagari, Bengali, Gujarati and Tamil examples. An order or transaction phrase
   must touch the target, allowing a linking “is” on the left. On the right, require
   explicit phrases like “is my order ID”. Phone cues can have up to three
   intervening words. These are starting heuristics for the development set.
4. Evidence records the dictionary phrase, predicted role, side and distance in
   intervening words. `UNKNOWN` means no cue matched or the matched roles conflict.
   No confidence scores or ML models are used.
5. [The opt-in detector](app/detectors/presidio.py) starts with Presidio Custom.
   It removes a PHONE mask only when the exact span has ten contiguous decimal
   digits and the rules predict an order or transaction reference. Other masks,
   including UPI addresses and formatted phones, stay unchanged. Incorrect
   reference predictions could expose real numbers. Use this experiment only
   with synthetic examples.
6. [The evaluator](evaluation/context.py) joins predictions to labels by position
   after classification. Coverage is the fraction of labeled spans given a definite
   role. Accuracy among decisions excludes abstentions and missed spans, which the
   report counts separately. A correct fallback mask can coexist with an unknown role.

Review `MSG_030` for two different decisions, `MSG_031` for a phone and a transaction
reference, and `MSG_001` for an abstention. New dictionary entries should have
positive and misleading examples in [the rule tests](tests/test_context_rules.py).
Keep the held-out evaluation split reserved until tuning ends.

## Step 14 · Score evidence and decide which masks to keep

The [privacy policy](app/services/privacy.py) is an opt-in experiment for synthetic
messages. The original `redact()` and the Step 13 benchmark are unchanged.
Run the default policy, compare all five configurations, or try stricter thresholds
in a separate directory.

```sh
.venv/bin/python -m evaluation --detector policy
.venv/bin/python -m evaluation --detector all
.venv/bin/python -m evaluation --detector policy --min-reference 90 --min-lead 35 --output-dir evaluation/reports/strict
.venv/bin/python -m pytest -q tests/test_privacy.py
```

Read the [policy report](evaluation/reports/policy-development.html) for individual
decisions, [JSON](evaluation/reports/policy-development.json) for the original rule
evidence and [comparison](evaluation/reports/comparison-development.html) for outcomes.

### Trace one message

```python
from app.detectors.presidio import PolicyDetector
from app.services.privacy import PrivacyPolicy, redaction_spans
from app.services.redactor import redact_entities

detector = PolicyDetector(PrivacyPolicy(min_reference=80, min_lead=35))
text = "Order ९८७६५४३२१०, call 8765432109, pay ravi@demo."
decisions = detector.decisions(text)
for d in decisions:
    print(d.entity.start, d.scores, d.action, d.reason)
result = redact_entities(text, redaction_spans(decisions))
print(result.redacted_text)
# Order ९८७६५४३२१०, call [PHONE], pay [UPI].
```

1. [PolicyDetector](app/detectors/presidio.py) starts with the resolved Presidio
   Custom masks. Step 13 predictions join by exact original start and end. Only
   existing PHONE masks are scored. Standalone references outside the phone
   detector, such as most 12-digit UTRs, pass through unchanged. UPI stays masked.
2. Compute three independent point totals. Use the strongest cue for each role
   so repeating the same word cannot inflate the score. A gap counts words
   between a cue and the number.

   | Evidence | Points |
   | --- | --- |
   | V1 phone format | 40 phone points |
   | Attached `+91` or `(+91)` | Add 20 phone points |
   | Phone cue | Add 35 minus 5 per intervening word |
   | Single-word order cue | 80 order points minus 10 per intervening word |
   | Longer order phrase or a transaction cue | 95 points for that role minus 10 per intervening word |

3. Keep masks for formatted phones, missing or conflicting evidence, and phone
   predictions. Only ten continuous decimal digits with a reference prediction
   are eligible for an exception. The reference must reach 80 points and beat
   the phone score by at least 35 points. Both comparisons include equality.
   For example, “Order” next to a candidate earns 80 versus 40, a lead of 40.
   “Order is” earns 70 versus 40, so the mask stays.
4. Check repeated values within this message. If a proposed exception duplicates
   a masked mobile number or a ten-digit UPI username, restore its mask. Compare
   normalized digits in memory only, including supported phone separators and
   country prefixes. Inspect `MSG_030` for this override. A different order ID stays
   visible in the example above.
5. [The evaluator](evaluation/evaluator.py) still scores V1’s original span labels.
   It also counts fully visible ten-digit reference spans that duplicate a
   labeled phone in that message. This narrow check catches a repeat even when
   the original phone span was masked. It does not measure all possible disclosures.

The weights and thresholds are initial engineering choices. They have no probability
interpretation. Labels are AI-generated, the development set is small, and misleading
reference language can still expose a phone. The Step 14 decision trace contains
offsets, dictionary evidence, points and reasons. Keep all experiments synthetic
and leave the held-out split reserved.

## Step 15 · Register entities and select a policy

1. [EntitySpec](app/registry.py) defines a label, its overlap priority, optional
   finder, Presidio name and default action. The editor groups labels without a
   finder or context rule under **Manual labels**. These can be annotated,
   masked by span and evaluated. Context rules recognize some ORDER_ID and
   TRANSACTION_ID formats.
2. [Policy profiles](config/policies.json) inherit registry defaults. The
   `payments` profile preserves IFSC and uses Step 14 reference exceptions.
   `strict` masks recognized order and transaction references and IFSCs.
   GSTIN defaults to masking in both. IFSC, GSTIN and both reference labels
   accept overrides. [Policy validation](app/policy.py) rejects unknown labels,
   invalid actions and attempts to disable mandatory masks.
3. [Overlap resolution](app/services/detector.py) prioritizes redaction over
   preservation, then higher numeric priority, then label for deterministic ties.
   [Redaction](app/services/redactor.py) derives placeholders from the label.
   Calling `redact(text)` alone skips contextual reference exceptions.

```python
from app.policy import PrivacyPolicy
from app.services.redactor import redact

text = "Order 9876543210, call 8765432109."
for name in ("payments", "strict"):
    policy = PrivacyPolicy.from_profile(name)
    print(name, redact(text, policy=policy).redacted_text)
# payments Order 9876543210, call [PHONE].
# strict Order [ORDER_ID], call [PHONE].
```

For manually labeled spans use `redact_entities(text, spans, policy=policy)`.
Pass the same policy to detection and redaction. The annotation preview always
uses registry defaults. The benchmark derives alternate expected output from
the original labels in memory. Compare detectors within the same profile.
See the [payments report](evaluation/reports/policy-development.html) and
[strict report](evaluation/reports/strict/policy-development.html).

```sh
.venv/bin/python -m evaluation --detector policy --profile strict
.venv/bin/python -m tools.sync_schemas --check
.venv/bin/python -m pytest -q tests/test_registry.py
```

To extend the catalog, add an `EntitySpec` in [the registry](app/registry.py).
For a staged label, attach a finder there. It receives normalized text and
returns original-position `Entity` spans. Run `python -m tools.sync_schemas`
and restart the editor. For experiments, `REGISTRY.register(spec)` and
`REGISTRY.with_detector(label, finder)` return independent registries. Supply one
using `PrivacyPolicy(registry=registry)`. The [extension test](tests/test_registry.py)
demonstrates this with a synthetic ticket.

## Step 16 · Detect Aadhaar and PAN

1. [Registry](app/registry.py) connects the existing labels to two finders.
   The regex pipeline and custom Presidio use the same rules. Each finder gets
   normalized digits, fullwidth ASCII and separators in original-text positions.
2. [Aadhaar](app/detectors/regex/aadhaar.py) accepts 12 digits starting with
   2–9, compact or in three groups of four separated by spaces or hyphens.
   It removes separators only for the [Verhoeff check](https://www.uidai.gov.in/images/46Circular_for_Implementation_of_Virtual_ID_UID_Token_and_Limited_KYC_0001_compressed.pdf).
   A typo can fail this check and leave the value visible. A 12-digit UTR can
   pass by chance and get masked. The grouped rule skips runs with an extra
   four-digit block to avoid partial card matches.
3. [PAN](app/detectors/regex/pan.py) checks the [holder code](https://wmstatic-prd.incometaxindia.gov.in/documents/d/guest/1-permanent-account-number-pan-pdf)
   in position four, a [serial from 0001 to 9999](https://incometaxindia.gov.in/Booklets%20%20Pamphlets/tpi_pan-book.pdf)
   and the surrounding letters. The final letter is checked for format only.
   Step 17 uses the same PAN pattern inside a GSTIN and returns one GSTIN span.
4. Both profiles mask detections even when nearby text says “order” or “UTR”.
   These local rules cannot confirm issuance or ownership. The editor still
   previews your labels so that independent annotations can reveal misses.

```python
from app.services.redactor import redact

result = redact("आधार २३४५ ६७८९ ०१२४, PAN abcpx1234d")
print(result.redacted_text)  # आधार [AADHAAR], PAN [PAN]
print(result.counts["AADHAAR"], result.counts["PAN"])  # 1 1
```

Run `.venv/bin/python -m pytest -q tests/test_identity_detectors.py` for the
[synthetic cases](tests/test_identity_detectors.py). Benchmark recall stays
undefined until the selected split has labeled examples for each new type.

## Step 17 · Detect GSTIN and IFSC

1. [GSTIN](app/detectors/regex/gstin.py) matches a compact 15-character
   [PAN-based registration number](https://dor.gov.in/files/inline-documents/Report_on_GST_Registration_0.pdf#page=8).
   In `27ABCPX1234D1ZW`, `27` is on the [e-way bill code list](https://docs.ewaybillgst.gov.in/apidocs/state-code.html),
   `ABCPX1234D` is the PAN, `1` is the registration code, `Z` is the marker and
   `W` is the check character. The [PAN rule](app/detectors/regex/pan.py) runs
   with token boundaries for standalone PANs and without them inside GSTINs.
2. Use `has_valid_gstin_checksum(value)` for a separate
   [Luhn mod 36 check](https://arthurdejong.org/python-stdnum/doc/2.2/stdnum.in_.gstin.html).
   A wrong alphanumeric check character still leaves the PAN readable, so
   both built-in profiles mask the entire structurally matching candidate.
   Unsupported state codes, internal separators and other malformed values can be missed.
   A custom `PRESERVE` action for GSTIN also exposes its embedded PAN.
3. [IFSC](app/detectors/regex/ifsc.py) matches the [RBI format](https://www.rbi.org.in/scripts/PublicationReportDetails.aspx?ID=695).
   In `DEMO0AB1234`, `DEMO` is the bank code, `0` is a literal zero and `AB1234`
   is the branch code. Neither detector queries a government or bank directory.
   An unrelated reference with the same format can match.
4. The [registry](app/registry.py) enables both finders in regex and custom
   Presidio. Detection returns both spans. Redaction counts only replacements.
   The editor previews your selected labels with default actions.

```python
from app.policy import PrivacyPolicy
from app.services.redactor import redact

text = "GSTIN २७ABCPX१२३४D१ZW, IFSC DEMO0AB1234"
for name in ("payments", "strict"):
    print(name, redact(text, policy=PrivacyPolicy.from_profile(name)).redacted_text)
# payments GSTIN [GSTIN], IFSC DEMO0AB1234
# strict GSTIN [GSTIN], IFSC [IFSC]
```

Run `.venv/bin/python -m pytest -q tests/test_gstin_ifsc.py` for the
[synthetic checks](tests/test_gstin_ifsc.py). Use the strict profile to score
IFSC masks on labeled messages.

## Step 18 · Email and bank account context

1. The [email finder](app/detectors/regex/email.py) accepts common dotted
   domains, subdomains and plus tags. Compare `buyer@demo` (UPI) with
   `buyer@demo.com` (email). Spaces around `@` require a direct cue such as
   `Email ID:` or `ईमेल`. The finder supports normalized ASCII addresses.
   Internationalized names, quoted local parts and other unusual forms can be missed.
2. The [account finder](app/detectors/regex/bank_account.py) checks 9–18
   digits, compact or in supported space/hyphen groups. This range is a V1
   heuristic. A cue such as `A/C No.`, `खाता संख्या` or `கணக்கு எண்` must
   immediately precede the value, or a phrase like `is my bank account`
   must follow it. A nearby refund, IFSC or UTR alone is insufficient.
   Without a cue, other rules can still recognize a phone or Aadhaar.
3. The [registry](app/registry.py) requires both masks. Explicit account
   context takes priority over phone and Aadhaar shapes. Complete email and
   UPI addresses take priority over numeric usernames. The
   [numeric classifier](app/detectors/context_rules.py) reuses the account cue.
   The editor previews selected annotations independently of these rules.

```python
from app.policy import PrivacyPolicy
from app.services.redactor import redact

text = "Email buyer@example.com, खाता संख्या १२३४ ५६७८ ९०१२, UTR 123456789012"
for name in ("payments", "strict"):
    print(name, redact(text, policy=PrivacyPolicy.from_profile(name)).redacted_text)
# payments Email [EMAIL], खाता संख्या [BANK_ACCOUNT], UTR 123456789012
# strict Email [EMAIL], खाता संख्या [BANK_ACCOUNT], UTR [TRANSACTION_ID]
```

Review [synthetic cases](tests/test_email_bank_account.py) with
`.venv/bin/python -m pytest -q tests/test_email_bank_account.py`.
The Step 18 development labels include the previously out-of-scope email
in `MSG_032`. The original held-out labels were left unchanged. Review their
coverage before using them to measure the new types.

## Step 19 · Indian passports and voter IDs

1. The [passport finder](app/detectors/regex/passport.py) accepts two
   [eight-character formats](https://gulfnews.com/uae/mandatory-indian-epassport-with-new-design-everything-indian-expats-in-uae-need-to-know-1.500328504).
   One letter takes seven digits (`P1234567`). Two letters take six (`AB123456`).
2. The [voter ID finder](app/detectors/regex/voter_id.py) checks the
   [ECI EPIC format, section 14.4](https://www.eci.gov.in/eci-backend/public/api/download?url=LMAhAK6sOPBp%2FNFF0iRfXbEB1EVSLT41NNLRjYNJJP1KivrUxbfqkDatmHy12e%2FzVx8fLfn2ReU7TfrqYobgImepSLHhDs6QMUfhXEGDDAHYzYuVrmdB19m1Nmp2WSGsImRtTgTRO1MFNU4n9O%2ByX3x0GJT8BBOykpekme9tfO1Y7lGP%2Bxeg9RmW2N9UqFTF#page=149).
   Three letters take seven digits (`ABC1234567`). This rule checks shape only.
   It skips legacy slash-separated IDs and does not verify the check digit.
3. The [shared context check](app/detectors/regex/document.py) normally accepts
   compact values. For supported spaces or hyphens and reference prefixes like
   `ORD` or `TXN`, it requires a matching label immediately before the value.
   Compare `ORD1234567` with `EPIC ORD1234567`. This can miss unlabeled variants.
   Other compact ticket codes matching a document shape can still be masked.
4. The [registry](app/registry.py) exposes both finders to the regex pipeline
   and custom Presidio. Both profiles mask every detected document. These
   local checks cannot verify issuance.

```python
from app.services.redactor import redact

text = "पासपोर्ट P१२३४५६७, EPIC ABC-১২৩৪৫৬৭, Order ORD-1234567"
print(redact(text).redacted_text)
# पासपोर्ट [PASSPORT], EPIC [VOTER_ID], Order ORD-1234567
```

Run `.venv/bin/python -m pytest -q tests/test_passport_voter_id.py` to review
the [synthetic cases](tests/test_passport_voter_id.py) separately from the benchmark.

## Step 20 · Card checksums and multilingual OTPs

1. The [card finder](app/detectors/regex/credit_card.py) looks for 13–19 digits
   in compact or common grouped formats. It removes internal spaces and hyphens
   only for validation. The mask covers the full original span.
2. [Luhn](https://developer.cybersource.com/docs/cybs/en-us/test-data/developer/all/so/test-data/best_practices_intro/checking_digit_scheme.html)
   leaves the rightmost digit unchanged and doubles every second digit moving
   left. Subtract nine from doubled values above nine. Accept totals divisible
   by ten. The finder also skips repeated single-digit placeholders. A typo
   can leave a card visible, and unrelated identifiers can pass by chance.
   This check cannot verify issuance or distinguish debit from credit cards.
3. The [OTP finder](app/detectors/regex/otp.py) checks 4–8 digits, including
   supported 3+3 and 4+4 groups. A direct cue can come before or after the
   code, as in `ओटीपी १२३४५६` or `123456 is your OTP`. Unfamiliar wording,
   alphanumeric codes and missing cues can cause misses. An ordinary six-digit
   order reference alone does not trigger an OTP mask.
4. Both [registry](app/registry.py) entries feed the regex pipeline and
   custom Presidio. Both profiles require the masks. An explicit account cue
   gives BANK_ACCOUNT priority over an accidental Luhn match. The context
   export uses the OTP cue and offsets without the code itself.

```python
from app.services.redactor import redact

text = "Card 4111 1111 1111 1111, आपका ओटीपी १२३४५६, Order 123456"
print(redact(text).redacted_text)
# Card [CREDIT_CARD], आपका ओटीपी [OTP], Order 123456
```

Review [synthetic tests](tests/test_credit_card_otp.py) with
`.venv/bin/python -m pytest -q tests/test_credit_card_otp.py`. The annotation
editor previews the labels you select. Use synthetic messages only.

## Step 21 · Trace a gateway request

With the [local server running](#run-the-privacy-gateway), send a synthetic message.

```sh
curl -sS http://127.0.0.1:8000/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"Order 9876543210, मेरा फोन ८७६५४३२१०९ और UPI asha@demo है। Refund pending hai.","policy":"payments"}'
```

1. [FastAPI middleware](app/main.py) generates a fresh request ID and sets
   `X-Request-ID` and `Cache-Control: no-store` on responses. The
   [request model](app/models/gateway.py) accepts one nonblank message of up to
   4,000 characters. The optional policy is `payments` (default) or `strict`.
   Extra fields such as a destination or mask overrides are rejected.
2. The public route calls [redact](app/services/redactor.py) with the chosen
   policy. The existing registry runs its 12 finders, resolves overlaps,
   applies contextual decisions and replaces spans in the original text.
3. The [forwarding function](app/services/gateway.py) accepts a redaction
   result and posts just its processed message to the private
   [mock LLM](app/mock_llm.py) at `/generate`. HTTPX uses an in-process ASGI
   transport. No network connection, API key or second server is needed
   for inference. The mock selects a canned response using the processed text.
4. Inspect `redacted_text`, `reply`, `redaction_counts`, `request_id`,
   `destination` and `policy` in the JSON response. Counts include only
   replacements. Compare the request ID to the terminal audit event.
   The event includes destination, counts, policy and HTTP status. It omits
   message text and replies. Step 23B also saves this metadata in SQLite.

Invalid payloads return 422 without echoing the body. A redaction failure
returns 503 and stops forwarding. A mock failure or invalid reply returns 502.
The mock call has a five-second deadline and returns 504 on timeout.

Only requests sent to this gateway go through redaction. The chat endpoints
are unauthenticated and use the local mock. Keep the demo bound to loopback.
Send messages in the JSON body
and keep access logging disabled to avoid recording query strings.

Run `.venv/bin/python -m pytest -q tests/test_gateway.py` to check the
[actual payload and error paths](tests/test_gateway.py).

## Step 22 · Use the OpenAI Python SDK

Run `uv sync --locked` for the SDK dev dependency. With the local gateway running,
try [Swagger](http://127.0.0.1:8000/docs) or run this in the project environment.
The [Python SDK](https://github.com/openai/openai-python) points to the loopback
server. Use the dummy key below and synthetic messages only.

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8000/v1", api_key="local-demo")
messages = [
    {"role": "system", "content": "Help with UPI payments."},
    {"role": "user", "content": "मेरा फोन ९८७६५४३२१०, UPI asha@demo. Refund pending hai."},
]
reply = client.chat.completions.create(model="dpdp-mock", messages=messages)
print(reply._request_id, reply.choices[0].message.content)
```

1. `GET /v1/models` lists the local `dpdp-mock` model. `POST /v1/chat/completions`
   accepts a text subset of [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create/).
   [Validation](app/models/completions.py) accepts 1–32 system, developer, user
   or assistant messages, up to 4,000 characters each and 16,000 in total.
   Adjacent text parts (up to 64 per message) are joined before detection.
   Images, tools, metadata and unknown fields return 400.
2. [Redaction](app/services/redactor.py) runs on every turn with the payments
   policy. Pass `extra_headers={"X-Privacy-Policy": "strict"}` to select strict.
   Context stays local to each message. If a phone matches an apparent order
   number elsewhere in this request, both get masked. Values split across
   separate messages can still be missed. Resend history with each call.
3. The [gateway](app/services/gateway.py) sends only roles and processed text
   to the private mock. Here the user turn becomes
   `मेरा फोन [PHONE], UPI [UPI]. Refund pending hai.` The mock answers the
   latest user message. Compare the printed request ID to the terminal audit
   event for PHONE and UPI counts. No API key is forwarded.
4. The [response adapter](app/completions.py) returns one assistant choice.
   For `stream=True`, it buffers the mock reply and sends SSE chunks ending
   in `[DONE]`. This simulates streaming. The mock accepts temperature,
   top_p and either token limit but ignores them. It reports no token usage.

A redaction error stops the whole request with 503. Mock errors and timeouts
return 502 and 504 before streaming begins. Run
`.venv/bin/python -m pytest -q tests/test_completions.py` to inspect the
[SDK and forwarding tests](tests/test_completions.py).

## Step 23A · Initialize the SQLite audit database

From the project root, run the optional setup command and inspect the database.
Use Python's built-in SQLite driver with SQLite 3.38+ and JSON functions enabled.

```sh
.venv/bin/python -m app.storage.audit
sqlite3 -readonly var/audit.sqlite3 '.tables'
sqlite3 -readonly var/audit.sqlite3 '.schema'
```

1. [Database setup](app/storage/audit.py) creates the local file with schema
   version 1. Running it again keeps existing records. Git ignores the file
   and SQLite journal files. Gateway startup also runs this setup.
2. [Schema](app/storage/schema.sql) stores one row per request in `audit_events`.
   It contains a server-generated UUID, UTC time, destination, policy, HTTP
   status and latency in milliseconds. Invalid inputs can have a null policy.
   There are no fields for prompts, replies, API keys or raw identifiers.
3. A count such as `{"PHONE": 2, "UPI": 1}` maps to two rows in
   `audit_redaction_counts` sharing the same request ID. Only registered
   labels and positive integer counts are accepted. A request with no
   replacements needs no count rows.
4. Use `audit_connection()` for each transaction. It enables foreign keys so
   deleting a request also removes its counts. An error rolls back the entire
   transaction. The [tests](tests/test_audit_storage.py) demonstrate this
   on temporary files. Step 23C exposes this operation through a protected route.

Run `.venv/bin/python -m pytest -q tests/test_audit_storage.py` to review the schema checks.

## Step 23B · Trace an automatic audit write

With the [local gateway running](#run-the-privacy-gateway), send a synthetic
request. Match the response's `X-Request-ID` with the rows from this query.

```sh
curl -i http://127.0.0.1:8000/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"UPI asha@demo, फोन ९८७६५४३२१०. Refund pending."}'

sqlite3 -readonly -header -column var/audit.sqlite3 '
  SELECT request_id, created_at, destination, policy, status_code, latency_ms,
         entity_type, count
  FROM audit_events LEFT JOIN audit_redaction_counts USING (request_id)
  ORDER BY created_at DESC, request_id DESC, entity_type LIMIT 10;'
```

1. [Middleware](app/main.py) records one event for each POST to `/v1/chat`
   or `/v1/chat/completions`, including invalid input and gateway failures.
   Destination is the configured target even if forwarding was blocked.
   Latency measures processing until response headers are ready, excluding
   the SQLite write and streaming delivery.
2. [record_event](app/storage/audit.py) writes the event and all replacement
   counts in a single transaction on a worker thread. The sample shows PHONE
   and UPI with the same ID. Chats with no replacements have no child rows.
3. The middleware waits for commit before returning `X-Audit-Status: stored`.
   Startup fails if database setup fails. If a later write fails, the response
   keeps its original status and returns `X-Audit-Status: unavailable`. The
   terminal logs the request ID and `audit_write_failed`. The gateway never
   repeats the LLM call to recover an audit write.

Run `.venv/bin/python -m pytest -q tests/test_audit_middleware.py tests/test_audit_storage.py`
for the [integration checks](tests/test_audit_middleware.py) and schema tests.
They use temporary databases.

## Step 23C · Review and delete audit events

The [audit router](app/audit_api.py) uses a single local admin bearer token for
all audit records. Anyone with that token can read and delete any event.
Keep it private. The chat SDK's dummy key and a request ID do not grant access.

For local setup on macOS or Linux, create a private token once and pass it
to the server at startup. The app reads `DPDP_AUDIT_TOKEN` from the environment.
The optional local file is ignored by Git. Omit the token to disable audit
management (503). Chat and automatic logging continue to work.

```sh
.venv/bin/python -m app.storage.audit
if [ ! -e var/audit.token ]; then
  (umask 077 && .venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))' > var/audit.token)
fi
DPDP_AUDIT_TOKEN="$(cat var/audit.token)" .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

1. In a second terminal on macOS, run `pbcopy < var/audit.token`. In
   [Swagger](http://127.0.0.1:8000/docs), click **Authorize** and paste just
   the token into **AuditToken**. Outside Swagger, send it in the
   `Authorization: Bearer <token>` header. Missing or incorrect credentials
   return 401 when access is enabled.
2. Send a new synthetic chat using the [demo](http://127.0.0.1:8000/) and
   copy its request ID. Use this test ID for the following steps.
3. Try `GET /v1/audit?limit=20&offset=0` and `GET /v1/audit/{request_id}`.
   Pages contain up to 100 events, ordered by UTC timestamp and then ID,
   newest first. Each event includes its redaction counts. The response
   header identifies this API call. The JSON request ID identifies the chat.
4. `DELETE /v1/audit/{request_id}` permanently removes that SQLite event and
   its linked count rows. The receipt counts rows, so two PHONE replacements
   and one UPI replacement remove two count rows. A repeat lookup or delete
   returns 404. The operation does not erase terminal output, backups or
   copies outside this database. Log out of Swagger after testing.

Run `.venv/bin/python -m pytest -q tests/test_audit_api.py` for
[isolated authorization, pagination, deletion and rollback tests](tests/test_audit_api.py).

## Project layout

| Directory | V1 responsibility |
| --- | --- |
| `app/main.py`, `app/demo.html` | Serve the FastAPI gateway, audit metadata and interactive demo |
| `app/audit_api.py` | Protect audit list, lookup and deletion with an admin token |
| `app/mock_llm.py` | Respond to processed prompts in a separate private ASGI app |
| `app/preprocessing/` | Normalize Unicode digits and extract context for each numeric candidate |
| `app/detectors/regex/` | Find registered identifiers using format and local context rules |
| `app/detectors/context_rules.py` | Predict a numeric role and explain the matched cues |
| `app/detectors/presidio.py` | Configure built-in and custom Presidio analyzers and return V1 spans |
| `app/detectors/presidio_recognizers.py` | Expose registered Unicode-aware rules to Presidio |
| `app/models/` | Define entity spans and gateway request and response models |
| `app/services/` | Resolve overlaps, apply policies, redact text and forward the result |
| `app/storage/` | Initialize the SQLite audit schema and manage transactions |
| `datasets/` | Keep synthetic development and evaluation messages separate |
| `tools/` | Local annotation server, browser editor and context dataset builder |
| `tests/` | Check individual cases with `python -m pytest` from the project root |
| `evaluation/` | Measure precision, recall and false redactions on order references |
| `docs/` | Record design decisions |

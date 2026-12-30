# Numeric context classification

The classification question is what a particular number means in a support message.
One message may produce zero, one or several examples. A single set of digits can
play two roles. Identify each occurrence by `(message_id, start, end)`.

## Source and labels

Edit the original synthetic messages with the [labeling guide](../labeling_guidelines.md)
and local annotation tool. Regenerate [development.jsonl](development.jsonl) with
`.venv/bin/python -m tools.build_context_dataset`. Direct edits to this generated
file will be overwritten. The [JSON Schema](schema.json) defines one row per line.

| Label | Evidence to look for | Example with the candidate hidden |
| --- | --- | --- |
| `PHONE` | A contact, registered mobile, callback or SMS destination | मुझे [TARGET] पर कॉल करो। |
| `ORDER_ID` | An order, booking or purchase reference | ऑर्डर [TARGET] अजून प्रलंबित आहे. |
| `TRANSACTION_ID` | A transaction reference or UTR | UTR [TARGET] se payment check karo. |
| `BANK_ACCOUNT` | A bank account number identified by the surrounding words | खाता संख्या [TARGET] है। |
| `OTP` | A one-time code for login, payment or verification | [TARGET] आपका ओटीपी है। |

UPI and email addresses follow the address detection path. A numeric username
inside an address stays part of that address. Unclear messages such as
“Check [TARGET]” should stay outside the scored files until reviewed. The extractor
can return an unlabeled candidate for such text. A missing annotation never
automatically assigns a role or authorizes preserving a number in the gateway.

## How a row is built

1. [Extract contexts](../../app/preprocessing/context.py) from the original text.
   Normalize one code point at a time. Temporarily cover address-like tokens with
   equal-length filler so that phone-shaped usernames cannot become targets.
2. Combine V1 mobile formats with standalone 10–12 digit strings and `ORD-`
   followed by digits. Include cued bank account and OTP spans as well.
   This can bias the export toward cues the rules already recognize.
   Review missed annotations separately. Keep the longest span at the same
   start and skip nested matches. Offsets refer to the original Python string,
   with the end excluded.
3. Slice the gaps between candidate positions. Mask address-like tokens as
   `[ADDRESS]`, remaining decimal runs as `[NUM]` and literal input markers as
   `[LITERAL]`. Mark the selected occurrence with `[TARGET]` and nearby candidates
   with `[OTHER_NUMBER]` regardless of their actual labels.
4. Keep up to six whitespace-delimited tokens on either side by default.
   Stop at common sentence punctuation, including the danda `।`, or a line break.
   Retain abbreviations like “order no.”. Try `extract_contexts(text, window=3)`
   to inspect a shorter window. This is a heuristic and can miss distant cues.
5. [Join labels](../../tools/build_context_dataset.py) only by exact original
   positions within the source message. An unmatched candidate or annotation
   produces a review warning with the message ID and offsets. Exclude the
   unmatched span from the labeled export. Check warnings before training.

## What future models may use

| Fields | Purpose |
| --- | --- |
| `features.left`, `features.right` | Separate feature spaces for words before and after the target |
| `features.marked_text` | Ordered input for word n-grams or target-aware embeddings |
| `label` | Supervised learning answer |
| `message_id`, `template_id`, `languages`, `split` | Grouping, auditing and language breakdowns |
| `start`, `end`, `window` | Reproducing and reviewing the extraction |

Use only the feature fields as model inputs. Plain unigram counts over the whole
marked sentence can lose the target's position. Compare separate left and right
vectors with order-sensitive alternatives. Fit vocabularies, TF-IDF weights and
other learned transformations on training data only.

The initial development export contains 26 examples from 24 messages in 15
template families. The labels were AI-generated and need human review. Inspect
`MSG_030` for repeated digits and `MSG_031` for a phone and a UTR. Check that
the retained window gives a reviewer enough evidence to label each occurrence.
Add paired examples where the same number format occurs in different roles,
including more transaction references and underrepresented scripts.

For future training and validation, group by `template_id` before splitting.
Keep every occurrence, translation and close variant in its family's partition.
Check class and language counts after grouping. The existing 15 evaluation
messages stay reserved for final scoring. No training split has been created yet.

Use synthetic messages only. The masking rules cover specific formats and other
free text can still contain identifying information. Keep these windows out of
production logs.

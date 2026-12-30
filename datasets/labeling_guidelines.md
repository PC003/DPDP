# Labeling multilingual UPI support messages

For each synthetic message, mark **what each identifier means in context**. A simple detector may miss a label or mask extra text. Those differences are what we want to measure.

Review [seven worked examples](examples.jsonl) alongside the [schema for a single record](message.schema.json). The examples are for practice only. Keep them and their close variants out of the scored dataset.

## 1. Write one original message

Use invented messages and identifiers. Write the text as a customer might type it, including spacing, typos, emoji and native digits. Keep the original script. Label the final text before normalization or transliteration. After any edit, recalculate the positions.

Use UTF-8 JSON Lines (JSONL). Each line holds one complete JSON object. There is no outer array or comma between records. This expanded view of `EX_001` shows all six required fields.

```json
{
  "id": "EX_001",
  "template_id": "callback",
  "languages": ["mr-Deva"],
  "text": "मला ९८७६५४३२१० वर कॉल करा.",
  "entities": [{"type": "PHONE", "start": 4, "end": 14}],
  "expected_redacted_text": "मला [PHONE] वर कॉल करा."
}
```

Give each new message a stable ID such as `MSG_001`. Assign one `template_id` to all translations, spelling variants and digit substitutions of the same underlying sentence. Distinct sentences about the same topic can have separate template IDs.

## 2. Tag language and script

Write each tag once, in order of first appearance. The first part identifies the language and the second identifies the writing system. Romanized Marathi and Hinglish can share a script while using different languages.

| Phrase | Tags |
| --- | --- |
| Call me | `["en-Latn"]` |
| मुझे कॉल करो | `["hi-Deva"]` |
| Mujhe paise wapas chahiye | `["hi-Latn"]` |
| Mera payment failed hai | `["hi-Latn", "en-Latn"]` |
| मला कॉल करा | `["mr-Deva"]` |
| Mala call kara | `["mr-Latn", "en-Latn"]` |
| টাকা ফেরত আসেনি | `["bn-Beng"]` |

Count English words written in English, such as `call`. Treat borrowed words in native spelling, such as `कॉल`, as part of the surrounding language. Ignore identifiers, digits, punctuation and acronyms like UPI when assigning language tags. A Latin-script payment handle alone does not make a Hindi message bilingual.

## 3. Decide what each span means

The [registry](../app/registry.py) supplies all labels and their default preview
actions. The original benchmark covers PHONE, UPI, ORDER_ID and TRANSACTION_ID.
New examples can include AADHAAR, PAN, GSTIN, IFSC, EMAIL, BANK_ACCOUNT,
PASSPORT, VOTER_ID, CREDIT_CARD and OTP. Label by the intended role in context,
including cases where an automatic finder might fail.
IFSC stays visible by default. Save the default preview even when evaluating a
stricter policy later.

A span is the exact piece of text occupied by one identifier. Use the words associated with that occurrence. Apply the same decisions in every language.

| Label | Include in the span | V1 expected action |
| --- | --- | --- |
| `PHONE` | A mobile contact number, including an attached country prefix, its parentheses and internal separators, as in `(+91) 98765-43210` | Replace with `[PHONE]` |
| `UPI` | The full payment address, including the username, `@` and handle, as in `9876543210@demo` | Replace with `[UPI]` once |
| `AADHAAR` | Full Aadhaar number, including any internal spaces or hyphens. Label by intended role even if a typo breaks the checksum. | Replace with `[AADHAAR]` |
| `PAN` | Complete standalone PAN, preserving case and digit script. A PAN inside a GSTIN belongs to the full GSTIN span. | Replace with `[PAN]` |
| `GSTIN` | Select the full registration number including its state code and check character. Label an intended GSTIN even if a typo breaks the checksum. | Replace once with `[GSTIN]` |
| `IFSC` | Select all 11 characters including the zero after the bank code. Exclude the word “IFSC”. | Preserve by default. The strict profile masks it. |
| `EMAIL` | Select the complete mailbox and domain, including any plus tag and internal spacing. Exclude angle brackets or sentence punctuation. | Replace with `[EMAIL]` |
| `BANK_ACCOUNT` | Select all account digits, including leading zeros and internal separators. Exclude the account label. Use the intended meaning even when the number resembles a phone or UTR. | Replace with `[BANK_ACCOUNT]` |
| `PASSPORT` | Select the full passport number, including its letter prefix and internal separators. Exclude words like “Passport No.” | Replace with `[PASSPORT]` |
| `VOTER_ID` | Select the complete voter ID including the letter prefix and internal separators. Exclude “EPIC” or “Voter ID”. | Replace with `[VOTER_ID]` |
| `CREDIT_CARD` | Select the whole synthetic payment card number, including internal separators. Leave expiry, currency and surrounding text outside the span. | Replace with `[CREDIT_CARD]` |
| `OTP` | Select the one-time code, including leading zeroes and internal separators. Exclude the cue. Ordinary order numbers and amounts keep their own meaning. | Replace with `[OTP]` |
| `ORDER_ID` | The order reference itself, including an integral prefix such as `ORD-` | Preserve for the order-number test |
| `TRANSACTION_ID` | The transaction reference or UTR value | Preserve for the reference test |

- Exclude surrounding spaces, labels such as “mobile no.” and sentence punctuation. Keep internal punctuation such as the dot in `mira.7@demo`.
- Use `@demo` as a synthetic payment handle and `@example.com` for email. Review `MSG_032` for both in one message.
- Label a complete UPI address once, even when its username resembles another identifier.
- Label an order reference as `ORDER_ID` even if it resembles a passport or EPIC. The intended role in the message determines the label.
- Label every occurrence, even repeated values. In `EX_002` the same digits appear as both an order ID and a callback number.
- Leave amounts, dates and other out-of-scope text as written. Use `"entities": []` if no label applies. An order-only message has an annotated order and zero redaction targets.
- If the intended role is unclear, mark the draft for review outside the scored files. For example, “Number 9876543210” alone could mean several things. Add a natural cue or set the sample aside. An empty list means you checked the message.

## 4. Find the exact positions in Python

Start `python` in the activated environment. Paste the original message and copy the exact identifier from it. Python counts Unicode code points starting at zero. The end is the first position after the identifier. Some visible letters contain multiple code points, so avoid counting by eye or using byte offsets.

```python
text = "मला ९८७६५४३२१० वर कॉल करा."
value = "९८७६५४३२१०"
start = text.index(value)
end = start + len(value)
print(start, end, repr(text[start:end]))
```

You should see `4 14 '९८७६५४३२१०'`. Save the numbers as integers. If Python raises `ValueError`, copy the substring again and check spaces, hyphens and digit script.

For identical values, start the second search after the first match.

```python
text = "Order ID 9876543210 hai, call 9876543210 pe karo."
value = "9876543210"
first = text.index(value)
second = text.index(value, first + len(value))
print(first, first + len(value), second, second + len(value))
```

The order occupies `[9, 19)` and the phone occupies `[30, 40)`. The expected result is `Order ID 9876543210 hai, call [PHONE] pe karo.`

## 5. Review the expected output

The [local editor](../README.md#review-or-add-labels) builds `expected_redacted_text` from the selected labels. Check it independently against the original, preserving all characters outside spans marked for redaction. For a message containing only an order ID, a transaction reference or no labels, the preview should match the original exactly.

The schema checks field names, types and allowed labels. Also check these relationships before accepting a record.

- Each span satisfies `0 <= start < end <= len(text)`. Read `text[start:end]` aloud and confirm its role.
- Spans run left to right with no overlap. Each next start is at least the previous end.
- Applying the default registry actions produces exactly the expected output, including punctuation.
- The ID is unique across files. No example ID beginning with `EX_` enters a scored file.

## 6. Split the first 50 messages before tuning

The initial 50 synthetic messages and their labels were generated by AI for human review. The first 35 are in `development.jsonl` and the remaining 15 are in `evaluation.jsonl`. The practice records in `examples.jsonl` are separate. Keep each template family entirely in one file as the dataset grows. Include phones, UPI IDs, both together, phone-shaped order numbers and messages without identifiers in both files. Include different scripts on both sides.

Use development examples to inspect failures and improve rules. Freeze the evaluation set before tuning. If an evaluation example informs a rule change, move its family into development and reserve fresh examples for the next independent evaluation.

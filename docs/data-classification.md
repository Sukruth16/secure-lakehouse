# Data Classification & Field Protection Map (v1.0)

## Classification levels
| Level | Definition | Default handling |
|---|---|---|
| Restricted | Regulated identifiers (PCI, national ID). Leak = regulatory penalty. | Tokenize at source; unprotect only by investigator role, audited + alarmed |
| Confidential | Customer PII. Leak = customer harm. | Tokenize or FPE at source; masked views per role |
| Internal | Business data, not identifying alone | Clear in storage; access via IAM/Lake Formation |
| Public | Safe to disclose | Clear |

Drivers: PCI DSS (card data), US financial-privacy obligations for customer data (e.g. GLBA), least privilege.

## Field protection map
Protection happens in the consumer (Step 3) **before** anything is written to S3.
Protegrity data elements verified in `step0/check_elements.py` (see Step 1.2 results).

| Field | Level | Method | Protegrity data element | Derived clear fields | Why |
|---|---|---|---|---|---|
| ssn | Restricted | Tokenize (deterministic) | `ssn` | `ssn_last4` | Join key for customer matching; support needs last 4 only |
| card_number | Restricted | Tokenize (deterministic) | `ccn` | `card_last4` | PCI; support needs last 4 only |
| account_number | Confidential | FPE (keeps 10 digits + leading zeros) | `fpe_numeric` | `account_last4` | Joins accounts↔transactions; downstream expects 10 digits |
| first_name, last_name | Confidential | Tokenize | `name` | — | PII |
| email | Confidential | Tokenize | `email` *(confirm in 1.2)* | `email_domain` | Masked email for analysts derived from domain |
| phone | Confidential | Tokenize | `phone` | `phone_last4` | |
| street | Confidential | Tokenize | `address` | — | |
| city, state | Internal | Clear | — | — | Coarse location, useful for analytics |
| zip | Confidential | Tokenize | `zipcode` | `zip3` (first 3 digits) | Full zip + DOB can re-identify people |
| dob | Confidential | Tokenize | `datetime` *(format per 1.2)* | `birth_year`, `age_band` | Analysts get year/band, never the date |
| customer_id | Internal | Clear | — | — | Synthetic surrogate key, not PII |
| amount_cents, currency, merchant, mcc, channel | Internal | Clear | — | — | Needed in clear for analytics/fraud |
| event_id, event_ts, txn_id | Internal | Clear | — | — | Technical metadata |

## Rules
1. **Fail-closed:** if any Restricted/Confidential field cannot be protected, the whole record goes to quarantine. It is never written in clear.
2. **No clear PII in logs:** logs contain event_id, field names and error codes only.
3. **Deterministic tokens** for join keys (ssn, card_number, account_number) — verified by smoke test.
4. **Normalize before protecting** (e.g. SSN = 9 digits, no dashes); different formats produce different tokens.

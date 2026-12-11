# Data Contract — Synthetic Banking Events (v1.0)

Producer: `producer/generate.py` (plays the "application team").
Consumer: `protection/` consumer (plays the central tokenization service).
**All data is synthetic.** No real customer data, nothing from any employer.

## Envelope (every event)
| Field | Type | Rules |
|---|---|---|
| event_id | string (UUID v4) | Unique per event. Duplicates may arrive; consumers dedupe on this. |
| event_type | string | `customer_created` \| `account_opened` \| `transaction` |
| event_ts | string (ISO-8601 UTC, `Z`) | Event time, not processing time |
| schema_version | string | `"1.0"` |
| payload | object | One of the payloads below |

## customer_created
| Field | Type | Format / rule |
|---|---|---|
| customer_id | string | `C` + 7 digits, e.g. `C0000042` |
| first_name, last_name | string | |
| ssn | string | **9 digits, no dashes.** Synthetic range: starts with `9` (never issued as an SSN). |
| dob | string | `YYYY-MM-DD` |
| email | string \| null | Lowercase, `@example.com` only (reserved domain). May be null. |
| phone | string | 10 digits, no punctuation |
| street, city, state, zip | string | `zip` is a 5-character **string** (keeps leading zeros) |

## account_opened
| Field | Type | Format / rule |
|---|---|---|
| account_number | string | **10 digits, leading zeros allowed** — never an integer |
| customer_id | string | Must reference an existing customer |
| account_type | string | `checking` \| `savings` \| `credit` |
| card_number | string | 16 digits, Luhn-valid, synthetic |
| opened_date | string | `YYYY-MM-DD` |

## transaction
| Field | Type | Format / rule |
|---|---|---|
| txn_id | string | `T` + 9 digits |
| account_number | string | 10 digits (same rules as above) |
| amount_cents | integer | Positive integer. **Never floats for money.** |
| currency | string | `USD` |
| merchant | string | |
| mcc | string | 4-digit merchant category code |
| channel | string | `card_present` \| `online` \| `atm` \| `transfer` |

## Contract violations (deliberately generated for testing)
- Duplicate events (same `event_id`) → deduplicated in silver (Step 4)
- Null email → allowed, passed through as null
- Invalid SSN (empty / wrong length / null) → **quarantined** by the consumer (Step 3)
- `account_number` sent as integer (leading zeros lost) → **quarantined** (Step 3)

## v1.1 change (Step 4) — customer_updated
- New event_type `customer_updated`: same payload and rules as `customer_created` (full snapshot after a change).
- Approved before the producer sent it; the protection map was updated first.
- Before approval, unknown event types are quarantined (`UNKNOWN_EVENT_TYPE`) — fail-closed for schema drift.

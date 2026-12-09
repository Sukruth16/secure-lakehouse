# Role Access Matrix (v1.0)

Roles are personas (groups/service accounts), never individual people.
Legend: **T** = token, **M** = masked/derived only (e.g. last 4, year, band), **C** = clear, **—** = no access.

| Persona | SSN / card / account | Name / email / phone / address | DOB | Amounts & merchant | Unprotect? | Enforced by |
|---|---|---|---|---|---|---|
| Pipeline service | T (writes) | T | T | C | ❌ protect-only | Protegrity user `admin` (smoke-tested protect-only); IAM role write-only to bronze |
| Data engineer | T | T | T | C | ❌ | IAM role: read/write silver/gold, no detokenize Lambda |
| Data analyst | T | M (email domain) | M (birth year) | C | ❌ | Lake Formation + masked view |
| Business analyst | — | — | — | Gold aggregates only | ❌ | Lake Formation: gold tables only |
| Data scientist | T (joinable) | T | M (age band) | C | ❌ | Lake Formation + view |
| Customer support | M (last 4) | C (via audited lookup) | — | C | ❌ | View with last-4 columns; name/phone via detokenize-lite path |
| Fraud investigator | C per case | C | C | C | ✅ audited + alarmed | Detokenize Lambda (Protegrity user `finance`), CloudTrail + CloudWatch alarm |
| Platform admin | — | — | — | — | ❌ | IAM: infra only, explicit deny on data buckets' objects |
| Security / policy admin | — | — | — | — | ❌ (manages policies, not data) | IAM: KMS key policy + IAM admin, no data reads |

## Evidence from Protegrity demo policy (smoke test, Step 0.8)
| Demo user | PII (name) | PCI (card) | Protect |
|---|---|---|---|
| admin | token returned (blocked) | token returned (blocked) | ✅ |
| finance | clear | clear | — |
| hr | clear | blocked | — |
| marketing | clear | blocked | — |
Finding: unauthorized unprotect returns the **token**, not null.

## Separation of duties
- Whoever manages infrastructure (platform admin) cannot read data.
- Whoever manages policies (security admin) cannot read data.
- The only role that can see clear Restricted data (investigator) cannot change infrastructure or policies.

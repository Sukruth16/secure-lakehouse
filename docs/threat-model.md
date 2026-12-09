# Threat Model — STRIDE (v1.0)

## Assets (what we protect)
1. Restricted data: SSN, card number. 2. Confidential PII. 3. Protegrity credentials & AWS credentials.
4. Detokenization capability. 5. Audit logs (CloudTrail/CloudWatch). 6. Terraform state.

## Trust boundaries
Producer → stream (Redpanda) → **protection consumer** → S3 (bronze/silver/gold) → query layer (Athena/Lake Formation) → personas.
Clear PII exists **only** between producer and the protection consumer. Everything after is tokens.

## Threats & mitigations
| # | STRIDE | Threat | Mitigation | Step | Verified by |
|---|---|---|---|---|---|
| 1 | S | Stolen AWS credentials | No access keys; `aws login` temp creds; MFA on Builder ID; GitHub OIDC (no stored keys) | 0, 6 | Step 0.5 identity check |
| 2 | S | Stolen Protegrity credentials | `.envrc` git-ignored + chmod 600; AWS Secrets Manager for cloud workloads; gitleaks in CI | 0, 2, 6 | gitleaks scans |
| 3 | T | Bronze data modified/deleted | KMS encryption; bucket policy deny non-TLS; versioning; write-only pipeline role | 2 | Bucket policy tests |
| 4 | T | Terraform state tampered/leaked | Remote state in encrypted, versioned S3; never committed (`.gitignore`) | 2 | `git ls-files` check |
| 5 | R | Investigator denies detokenizing | Every unprotect call logged with caller identity (CloudTrail + Lambda logs) | 5 | Audit log review |
| 6 | I | Clear PII written to S3 | Tokenize **before** storage; fail-closed quarantine; tests assert no clear values in bronze | 3 | Bronze scan test |
| 7 | I | Clear PII in logs | Sanitized logging (event_id + error codes only) | 3 | Log grep test |
| 8 | I | Token join keys break silently (format mismatch) | Normalization rules in data contract; leading-zero & determinism tests | 1, 6 | Smoke test + pytest |
| 9 | D | Protegrity API down / rate limited (50 req/s, 10k/day) | Bulk calls; retry with backoff; fail-closed to quarantine (never fail-open) | 3 | Break-it drill (Step 7) |
| 10 | E | Unauthorized role calls detokenize | Lambda resource policy: investigator role only; CloudWatch alarm on spikes | 5, 6 | Per-persona access tests |
| 11 | E | Admin reads data | Separation of duties: platform admin explicit deny on data objects | 2, 5 | Persona tests |
| 12 | I | Misconfigured public bucket | Block Public Access on all buckets; checkov/tfsec in CI | 2, 6 | Scanner results |

## Out of scope (documented, not mitigated)
- Compromise of the developer laptop itself.
- Protegrity's hosted service security (vendor responsibility).
- Real production data (project uses synthetic data only).

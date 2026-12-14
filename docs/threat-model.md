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

## Step 5B additions
| Threat | Mitigation | Test |
|---|---|---|
| Bulk extraction via detokenize (Information disclosure) | IAM: investigator only; max 10 tokens/call; field allowlist; spike alarm (>10 calls/5 min) | verify_step5_detok, drill 5B.4 (alarm email received) |
| Probing the detokenize API (Elevation of privilege) | Contract validation; rejected-requests alarm (≥3/5 min) | verify_step5_detok (alarm email received) |
| Repudiation ("I never looked that up") | CloudTrail data events record the caller role per Invoke; function audit line per call (no values); linked by request ID (21/21 verified) | audit_check_step5 |

**Design decision:** SSN is not detokenizable at all (Dev Edition policy grants no role unprotect on `ssn`, verified 2026-12-12; investigators verify identity with `ssn_last4`). Card numbers use Protegrity user `finance`, account numbers use `marketing`: a Dev Edition mapping; production would use one dedicated Protegrity role for this service.
**Finding:** the Protegrity SDK stamps bulk code 8 on every item when the HTTP call succeeds; a not-permitted item comes back as `None`. The function treats None, a non-8 code, or the token echoed back as "not revealed" (fail closed).
**Known gap (observed, not documented by AWS):** Lambda Invoke attempts denied by IAM did not appear in the trail (16 denied attempts, 0 records). Successful calls are fully recorded. Follow-up in Step 6/7: detection of denied attempts.
**Accepted risk:** the SNS alert topic is not CMK-encrypted (CloudWatch alarms cannot publish to topics using the AWS-managed SNS key). Alarm messages contain metric names and counts only. Production: dedicated CMK; alerts to a team mailbox or pager, not a personal inbox.
**Accepted risk:** the account admin (lakehouse-admin) can also invoke detokenize (break-glass). Such calls are recorded in CloudTrail; reviewed in Step 7.

## Step 6–7 additions (pipeline and operations)
| Threat | Mitigation | Test / evidence |
|---|---|---|
| Stolen CI credentials (Spoofing) | No stored AWS keys: GitHub OIDC, 1-hour sessions, trust pinned to this repo's immutable IDs | Plan + apply jobs log in via OIDC |
| Malicious or careless infrastructure change (Tampering / Elevation) | checkov gate with documented exceptions; plan before apply; required reviewer; protected `main` | Drill: admin-everything policy blocked on 8 rules |
| Pipeline grants itself more power (Elevation) | Apply role denied all writes to CI roles + OIDC provider; changes are break-glass (RB-4) | Policy review; `cicd_apply.tf` |
| Pipeline reads data (Information disclosure) | Plan and apply roles explicitly denied lake objects, results, logs, secret, detokenize | Policy review |
| Pipeline blinds audit or destroys key (Repudiation / DoS) | Apply role denied cloudtrail:StopLogging/DeleteTrail, kms:ScheduleKeyDeletion/DisableKey | Policy review |
| Fork PR abuses CI (Spoofing) | Fork PRs get no secrets and no OIDC token; apply only in `production` from `main` | GitHub platform behaviour + environment trust |
| Leaked secret in history (Information disclosure) | gitleaks on full history; RB-1 rotate-first | gitleaks job |
| Vulnerable dependency (Tampering) | pip-audit on app + pinned Lambda deps; tools isolated from app env | pip-audit job |
| Configuration drift (Tampering) | Drift check RB-6; artifacts built only in CI | `No changes` after CI apply |

**Accepted (solo project):** the deploy approver is the author (`prevent_self_review: false`); a team setup requires `true`.
**Known gap:** the apply job re-plans after approval; the reviewed and applied plans matched in our run, but a
production pipeline should pass the reviewed plan file between jobs.
**Still open from Step 5:** IAM-denied Lambda invokes are not recorded in the trail.

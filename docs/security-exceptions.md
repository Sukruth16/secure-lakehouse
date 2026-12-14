# Security exceptions register

Findings from automated scanners that were **accepted** or are **not applicable**, with the reason.
Owner: Sukruth (security engineering). Review all entries by **2027-03-31** or when the design changes.
Enforced in CI through `.checkov.yaml` (IaC) and inline `# nosec` comments (Python).

## Fixed in Step 6
| Check | Fix |
|---|---|
| CKV2_AWS_61 S3 lifecycle | Module expires old object versions after 90 days and aborts stalled uploads after 7 |
| CKV_AWS_338 log retention | Detokenize audit log kept 365 days |

## Accepted / not applicable — checkov (Terraform)
| Check | Decision | Reason | Revisit |
|---|---|---|---|
| CKV_AWS_18 S3 access logging | Accept | Sensitive access path audited via CloudTrail data events; extra log bucket not justified in dev | Prod |
| CKV2_AWS_62 S3 event notifications | N/A | No consumer reacts to uploads | — |
| CKV_AWS_144 cross-region replication | Accept (dev) | Single-region project; DR is a production decision | Prod |
| CKV_AWS_355 `*` resource in Allow | Accept | Admin roles use read-only describe/list actions that only support `*`; data access explicitly denied | — |
| CKV_AWS_67 multi-region trail | Accept (dev) | Region-locked to us-east-2; banks use an organization trail owned by security | Prod |
| CKV_AWS_35 trail CMK | Accept | SSE-S3 + log file validation; CMK needs a CloudTrail key-policy grant | Prod |
| CKV_AWS_252 / CKV2_AWS_10 trail to SNS / CloudWatch Logs | Accept | Planned with denied-attempt detection | Step 7 |
| CKV_AWS_158 log group CMK | Accept | Audit lines contain no tokens or values | Prod |
| CKV_AWS_26 SNS CMK | Accept | CloudWatch alarms cannot publish to topics using the AWS-managed SNS key; alarms carry counts only | Prod: dedicated CMK |
| CKV_AWS_117 Lambda in VPC | Accept (dev) | Protegrity Dev Edition is internet SaaS; NAT gateway cost | Prod: private connectivity |
| CKV_AWS_116 Lambda DLQ | N/A | Synchronous invocations only | — |
| CKV_AWS_115 reserved concurrency | Accept | New-account quota prevents reserving; max 10 tokens/call + spike alarm | Prod |
| CKV_AWS_173 env var CMK | Accept | Env holds the secret's name only | — |
| CKV_AWS_272 code signing | Accept (dev) | Production must-have: only pipeline-signed packages deploy | Prod |
| CKV_AWS_50 X-Ray | Accept | Observability, not a control; audit lines + CloudTrail trace each call | — |
| CKV2_AWS_57 secret rotation | Accept | Dev Edition credentials cannot be rotated by API; manual rotation runbook | Step 7 |

## Accepted — bandit (Python, inline `# nosec`)
| Check | Where | Reason |
|---|---|---|
| B311 random | producer/generate.py | Seeded PRNG on purpose: reproducible synthetic data; never used for tokens/keys |
| B105 hardcoded password | protection/consumer.py | `SECRET_ID` is the secret's name, not its value |

## Added in Step 7 (process exceptions)
| Item | Decision | Reason | Revisit |
|---|---|---|---|
| `prevent_self_review: false` on `production` | Accept (solo) | One-person project; a team must use `true` | When a second maintainer joins |
| `required_approving_review_count: 0` on `main` | Accept (solo) | GitHub never allows approving your own PR | When a second maintainer joins |
| Apply re-plans after approval | Accept (dev) | Plans matched in practice; production should apply the reviewed plan artifact | Prod |
| gitleaks report uploaded as a workflow artifact on a public repo | Accept | Contains findings only; the scan is clean | If a finding ever appears: RB-1 |
| AccountFullAccessRole (AdministratorAccess) | Accept | Break-glass admin of the new AWS experience; used for bootstrap and RB-4 only | Quarterly access review |

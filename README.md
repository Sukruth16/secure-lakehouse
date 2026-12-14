# Secure Banking Lakehouse

A hands-on, **synthetic-data** banking lakehouse built to practise the job of a **data-protection security
engineer**: tokenize sensitive fields at ingestion with **Protegrity**, keep every stored copy tokenized,
give each persona exactly the slice of data it needs, allow a single audited path back to real values,
and deliver all of it through a **DevSecOps pipeline with no stored cloud keys**.

> All data is generated (Faker, seed 42). Nothing here is real customer data or any employer's internal material.

~~~mermaid
flowchart LR
  P[Producer<br/>synthetic events] --> K[(Redpanda<br/>banking.events.raw)]
  K --> C[Protection consumer<br/>fail-closed, Protegrity protect]
  C -->|tokens only| B[(S3 bronze)]
  C -->|pointers only| Q[(S3 quarantine)]
  B --> S[Spark: dedup, SCD2 on tokens] --> SV[(S3 silver)] --> G[(S3 gold + serving tables)]
  G --> A[Athena workgroup per persona<br/>Glue catalog, IAM table grants]
  G -.tokens.-> D[Detokenize Lambda<br/>investigator only, case ID, max 10]
  D --> PR[Protegrity unprotect]
  D -.-> CT[CloudTrail data events + alarms]
~~~

## What it demonstrates

| Area | Control | Proof |
|---|---|---|
| Ingestion | Fail-closed tokenization: an event is stored only if every sensitive field was protected | 665 consumed / 664 bronze / 1 quarantined (pointer only) |
| Storage | Tokens everywhere; SSE-KMS; TLS-only bucket policies; block public access; versioning + lifecycle | checkov, persona tests |
| Analytics | Joins and SCD2 change detection on **deterministic tokens**, never clear values | `tests/verify_step4.py` 11/11 |
| Access | 8 personas, table-level grants (Glue + S3 + workgroup), separation of duties via explicit Deny | `tests/verify_step5_access.py` 18/18 |
| Re-identification | One detokenize path: investigator only, case ID + justification, field allowlist, max 10 tokens, per-field Protegrity users, SSN never detokenizable | `tests/verify_step5_detok.py` 14/14 |
| Detection | CloudTrail data events linked to function audit lines by request ID; spike and rejection alarms to email | 21/21 linked; both alarms received |
| Pipeline | gitleaks, pytest, bandit, pip-audit, checkov (documented exceptions), OIDC read-only plan, approval-gated apply | PR checks; drill blocked on 8 rules |
| Governance | Threat model, exceptions register, runbooks, access review | `docs/` |

## Repository map

| Path | What |
|---|---|
| `producer/` | Synthetic event generator + Redpanda publisher |
| `protection/consumer.py` | Fail-closed protection consumer (Protegrity protect, quarantine pointers, sanitized logs) |
| `spark/` | Bronze → silver → gold (dedup, SCD2 on tokens, facts, aggregate, per-persona serving tables) |
| `lambda/detokenize/` | The audited detokenize service + pinned, reproducible build |
| `terraform/bootstrap/` | State bucket (local state, created once) |
| `terraform/envs/dev/` | KMS, zone buckets, CloudTrail, IAM personas, Glue/Athena, detokenize, alarms, CI identities |
| `terraform/modules/secure-bucket/` | Reusable hardened S3 bucket |
| `.github/workflows/ci.yml` | DevSecOps pipeline |
| `tests/` | Unit tests (`test_*.py`) and live verification scripts (`verify_*.py`, `*_test*.sh`) |
| `docs/` | Data contract, classification, access matrix, threat model, exceptions, runbooks, access review |

## How changes reach AWS

1. Branch → pull request. `main` is protected: no direct pushes, no force-push, 4 required checks, no bypass.
2. CI: **gitleaks** (full history) · **pytest + bandit + pip-audit** · **checkov** → then `terraform plan` through
   **GitHub OIDC** with a 1-hour **read-only** role that is explicitly denied from data, secrets, logs and detokenize.
3. Merge → the same gates run on `main` → the **apply** job waits in the `production` environment for a required
   reviewer → applies exactly the plan it printed, with an apply role that cannot read data, edit the pipeline's
   own identities, create long-lived credentials, stop CloudTrail or delete the KMS key.
4. Production artifacts (the Lambda package) are built **only in CI**. Laptop applies are break-glass only
   (see `docs/runbooks.md`).

## Running it

Prerequisites: AWS account (us-east-2), Terraform 1.17.x, Python 3.12, Docker, a Protegrity AI Developer
Edition account. Credentials live in a git-ignored `.envrc` (direnv) and in AWS Secrets Manager — never in code.

~~~bash
python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
python -m pytest -q                       # 20 unit tests, no credentials needed
docker compose -f infra/docker-compose.yml up -d
python -m producer.publish && python -m protection.consumer
python -m spark.bronze_to_silver && python -m spark.silver_to_gold
python -m tests.verify_step5_access       # live AWS checks (needs aws login)
~~~

## Known gaps and accepted risks (honest list)

- IAM-denied Lambda invokes were not recorded in CloudTrail in our tests: successful calls are fully audited,
  failed attempts to reach the vault are not yet detected (`docs/threat-model.md`).
- Single person project: the approver of a production deploy is also its author (`prevent_self_review: false`).
  In a team this must be `true` (four-eyes).
- The apply job re-plans after approval; a production pipeline would pass the reviewed plan file between jobs.
- Dev-only decisions (single region, no VPC for the Lambda, SSE-S3 trail) are listed with reasons in
  `docs/security-exceptions.md`.

## Cost

Roughly **$1–2 per month** at this scale: one customer-managed KMS key (about $1/month), one Secrets Manager secret
(about $0.40/month); S3, Lambda, Athena, Glue, CloudTrail data events and alarms cost cents. Teardown steps:
`docs/runbooks.md` → RB-7.

# Runbooks

Short, numbered procedures for the events this system can raise. Each one says **who** acts, **what first**,
and **how to prove it's done**. Owner for all: security engineering (Sukruth).

---

## RB-1 A secret was committed or exposed
**First action, always: rotate.** Reverting a commit does not un-leak a secret: forks, clones, caches and CI logs
may already hold it.
1. Identify the secret type from the gitleaks finding (Protegrity password/API key, other).
2. **Rotate at the source** (Protegrity Dev Edition portal → reset password / regenerate API key).
3. Update the stored copy: `aws secretsmanager put-secret-value --secret-id lakehouse/protegrity-dev --secret-string file://new.json`
   then `rm new.json`; update `.envrc`; `direnv allow`.
4. Force the detokenize Lambda to pick up the new value (it reads the secret at cold start): merge any no-op
   change to `lambda/` through the pipeline, or wait for its execution environments to recycle.
5. Verify the old credential is dead (old key returns an auth error) and the new one works (`tests/verify_step5_detok.py`).
6. Only then clean history (git filter-repo + force push via a ruleset bypass granted for this purpose) and record the incident.

## RB-2 Detokenize alarm fired (spike or rejected requests)
1. Acknowledge the email; note the alarm name and time window.
2. Who called: `python -m tests.audit_check_step5 2` (caller role, result, request ID per call — no values).
3. What was asked: case IDs, fields and counts in the function's audit lines for those request IDs.
4. Compare each case ID with the case-management system. Justified → document and close.
5. Unjustified or unknown → contain: in IAM, open `lakehouse-fraud-investigator` → **Revoke active sessions**;
   remove the invoke policy via a pipeline change if needed; escalate per incident process.
6. Afterwards: review whether thresholds (10 calls / 5 min, 3 rejections / 5 min) still fit real usage.

## RB-3 Routine Protegrity credential rotation (quarterly)
Same as RB-1 steps 2–5, scheduled, without the incident record. Dev Edition credentials cannot be rotated by API,
so this is manual (see exception CKV2_AWS_57).

## RB-4 Break-glass: change the pipeline's own identities
`cicd.tf` / `cicd_apply.tf` (OIDC provider, plan role, apply role) cannot be changed by the pipeline — by design.
1. Open a PR with the change; CI plans it (the plan role can read them).
2. After review, an admin applies **from a laptop**: `aws login --profile lakehouse-admin`, `terraform -chdir=terraform/envs/dev apply`.
3. Merge the PR so the code matches; run the drift check (RB-6) and expect `No changes`.
4. Record who, when and why in the PR.

## RB-5 Bootstrap state (the state bucket's own state)
`terraform/bootstrap` keeps its state on the laptop (it creates the remote state bucket, so it can't live there).
- Back it up after every change: copy `terraform/bootstrap/terraform.tfstate` to an encrypted, access-controlled location.
- If lost: `terraform import` the bucket and its configuration resources rather than recreating them.

## RB-6 Drift check (does AWS still match the code?)
`gh workflow run ci.yml --ref main` → the plan job must report `No changes` (exit code 0). Any change that isn't
from a merged PR is investigated: who changed it (CloudTrail), revert through the pipeline.

## RB-7 Teardown (end of project)
Order matters; the pipeline's apply role is deliberately unable to delete the trail or the key.
1. Empty versioned buckets (all versions + delete markers) or rely on `force_destroy` where set.
2. From a laptop as admin: `terraform -chdir=terraform/envs/dev destroy` (review the plan first).
3. The KMS key enters a 7–30 day waiting period; it is not billed while scheduled for deletion.
4. The Secrets Manager secret enters its recovery window.
5. `terraform -chdir=terraform/bootstrap destroy` last (state bucket).
6. GitHub: delete the `production` environment secrets and repository secrets.
7. Confirm in Billing that charges stop.

## RB-8 A CI gate fails
Never disable the gate. Read the finding; fix it, or — if it is a genuine exception — add it to
`.checkov.yaml` / an inline `# nosec` with the reason, **and** to `docs/security-exceptions.md` with an owner and review date.

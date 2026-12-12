"""Step 5 per-persona access tests (real AWS). Each persona assumes its role and runs Athena queries.

Prints PASS/FAIL, query state and a short failure CATEGORY only — never query results.
Usage: python -m tests.verify_step5_access
"""
import sys
import time

import boto3

REGION = "us-east-2"
DB = "lakehouse_gold"

# (persona, workgroup, table, expected)  — expected: allow = query SUCCEEDED, deny = blocked
QUERIES = [
    ("data-analyst", "wg-data-analyst", "serving_analyst_customer", "allow"),
    ("data-analyst", "wg-data-analyst", "fact_transactions", "allow"),
    ("data-analyst", "wg-data-analyst", "dim_customer", "deny"),
    ("business-analyst", "wg-business-analyst", "agg_daily_spend", "allow"),
    ("business-analyst", "wg-business-analyst", "fact_transactions", "deny"),
    ("data-scientist", "wg-data-scientist", "serving_ds_customer", "allow"),
    ("data-scientist", "wg-data-scientist", "serving_analyst_customer", "deny"),
    ("customer-support", "wg-customer-support", "serving_support_customer", "allow"),
    ("customer-support", "wg-customer-support", "fact_transactions", "deny"),
    ("fraud-investigator", "wg-fraud-investigator", "dim_customer", "allow"),
    ("fraud-investigator", "wg-fraud-investigator", "serving_support_customer", "deny"),
    ("platform-admin", "wg-data-analyst", "agg_daily_spend", "deny"),
    ("security-admin", "wg-data-analyst", "agg_daily_spend", "deny"),
    ("data-analyst", "wg-business-analyst", "agg_daily_spend", "deny"),   # someone else's workgroup
]
DENY_WORDS = ("denied", "not authorized", "permission", "insufficient", "forbidden")
# Without glue:GetTable, Athena reports the table as missing. The table DOES exist (another persona
# queries it in this same run), so for these tests "not found" means "hidden from this role".
HIDDEN_WORDS = ("does not exist", "not found", "table_not_found", "schema_not_found", "entitynotfound")


def role_session(account, persona):
    sts = boto3.client("sts", region_name=REGION)
    c = sts.assume_role(RoleArn=f"arn:aws:iam::{account}:role/lakehouse-{persona}",
                        RoleSessionName="step5-access-test")["Credentials"]
    return boto3.Session(aws_access_key_id=c["AccessKeyId"], aws_secret_access_key=c["SecretAccessKey"],
                         aws_session_token=c["SessionToken"], region_name=REGION)


def run_query(sess, workgroup, table):
    """Return ('allow'|'deny'|'error', detail). Never returns row data."""
    athena = sess.client("athena")
    try:
        qid = athena.start_query_execution(QueryString=f"SELECT COUNT(*) FROM {DB}.{table}",
                                           WorkGroup=workgroup)["QueryExecutionId"]
    except Exception as e:
        msg = str(e).lower()
        return ("deny", "blocked at start") if any(w in msg for w in DENY_WORDS) else ("error", type(e).__name__)
    for _ in range(90):
        st = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]
        if st["State"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(1)
    if st["State"] == "SUCCEEDED":
        return "allow", "SUCCEEDED"
    raw = st.get("StateChangeReason", "")
    reason = raw.lower()
    if any(w in reason for w in DENY_WORDS):
        return "deny", "FAILED: access denied"
    if any(w in reason for w in HIDDEN_WORDS):
        return "deny", "FAILED: table hidden from this role"
    return "error", f"{st['State']}: {raw[:150]}"


def main():
    account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    sessions, ok = {}, []
    for persona, wg, table, want in QUERIES:
        if persona not in sessions:
            sessions[persona] = role_session(account, persona)
        got, detail = run_query(sessions[persona], wg, table)
        passed = got == want
        ok.append(passed)
        print(f"{'PASS' if passed else 'FAIL'}  {persona:<18} {table:<26} expected {want:<5} got {got:<5} ({detail})")

    # admins: what they CAN do (manage, inspect) vs what they can't (data)
    pa, sa = role_session(account, "platform-admin"), role_session(account, "security-admin")
    gold = f"lakehouse-gold-{account}-{REGION}"
    checks = [
        ("platform-admin inspects bucket versioning", lambda: pa.client("s3").get_bucket_versioning(Bucket=gold), "allow"),
        ("platform-admin reads a gold object", lambda: pa.client("s3").get_object(
            Bucket=gold, Key="tables/agg_daily_spend/_SUCCESS"), "deny"),
        ("security-admin describes KMS key", lambda: sa.client("kms").describe_key(KeyId="alias/lakehouse-data"), "allow"),
        ("security-admin reads Protegrity secret", lambda: sa.client("secretsmanager").get_secret_value(
            SecretId="lakehouse/protegrity-dev"), "deny"),
    ]
    for name, fn, want in checks:
        try:
            fn()
            got = "allow"
        except Exception:
            got = "deny"
        ok.append(got == want)
        print(f"{'PASS' if got == want else 'FAIL'}  {name} (expected {want}, got {got})")

    print(f"== {sum(ok)} passed, {len(ok) - sum(ok)} failed ==")
    sys.exit(0 if all(ok) else 1)


if __name__ == "__main__":
    main()

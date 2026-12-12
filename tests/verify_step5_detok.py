"""Step 5B detokenize tests (real AWS). Never prints tokens or clear values — only PASS/FAIL.

Usage: python -m tests.verify_step5_detok
"""
import json
import sys
import time

import boto3
from botocore.exceptions import ClientError

from producer.generate import generate_events
from tests.verify_step5_access import REGION, role_session

FN = "lakehouse-detokenize"
JUSTIFICATION = "Card-not-present fraud alert: verifying customer identity for dispute review"
OTHERS = ["data-analyst", "business-analyst", "data-scientist", "customer-support",
          "platform-admin", "security-admin", "data-engineer", "pipeline"]


def athena_rows(sess, sql, workgroup):
    a = sess.client("athena")
    qid = a.start_query_execution(QueryString=sql, WorkGroup=workgroup)["QueryExecutionId"]
    while a.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]["State"] in ("QUEUED", "RUNNING"):
        time.sleep(1)
    rows = a.get_query_results(QueryExecutionId=qid)["ResultSet"]["Rows"][1:]
    return [[d.get("VarCharValue") for d in r["Data"]] for r in rows]


def invoke(sess, payload):
    """Return ('ok', body) | ('rejected', None) | ('denied', None)."""
    lam = sess.client("lambda")
    try:
        r = lam.invoke(FunctionName=FN, Payload=json.dumps(payload).encode())
    except ClientError as e:
        if e.response["Error"]["Code"] in ("AccessDeniedException", "AccessDenied"):
            return "denied", None
        raise
    body = json.loads(r["Payload"].read() or b"null")
    return ("rejected", None) if "FunctionError" in r else ("ok", body)


def main():
    account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    inv = role_session(account, "fraud-investigator")
    results = []

    def check(name, passed):
        results.append(passed)
        print(f"{'PASS' if passed else 'FAIL'}  {name}")

    # 1) the investigator finds tokens in gold (Athena), then detokenizes them for a case.
    #    Expected values come from the seeded synthetic generator; nothing is printed.
    rows = athena_rows(inv, "SELECT account_token, card_token FROM lakehouse_gold.dim_account "
                            "WHERE account_token IS NOT NULL AND card_token IS NOT NULL "
                            "ORDER BY customer_id LIMIT 3", "wg-fraud-investigator")
    accounts = [e["payload"] for e in generate_events() if e["event_type"] == "account_opened"]
    truth = {"account_number": {str(a["account_number"]) for a in accounts},
             "card_number": {a["card_number"] for a in accounts}}
    req = {"case_id": "CASE-000101", "justification": JUSTIFICATION}
    for i, field in enumerate(["account_number", "card_number"]):
        status, body = invoke(inv, dict(req, field=field, tokens=[r[i] for r in rows]))
        hits = sum(v in truth[field] for v in body["values"]) if status == "ok" else 0
        check(f"investigator detokenizes {len(rows)} {field} tokens; all match the synthetic source ({hits}/{len(rows)})",
              status == "ok" and hits == len(rows))
    req = dict(req, field="card_number", tokens=[r[1] for r in rows])

    # 2) the function enforces the request contract (these count as Errors -> rejected-requests alarm)
    for name, bad in [("11 tokens (max 10)", dict(req, tokens=["0"] * 11)),
                      ("missing justification", {k: v for k, v in req.items() if k != "justification"}),
                      ("ssn is not detokenizable (use ssn_last4)", dict(req, field="ssn"))]:
        check(f"investigator request rejected: {name}", invoke(inv, bad)[0] == "rejected")

    # 3) nobody else can even call it
    for persona in OTHERS:
        check(f"{persona} cannot invoke detokenize", invoke(role_session(account, persona), req)[0] == "denied")

    # 4) the investigator never touches Protegrity credentials directly
    try:
        inv.client("secretsmanager").get_secret_value(SecretId="lakehouse/protegrity-dev")
        check("investigator cannot read the Protegrity secret", False)
    except Exception:
        check("investigator cannot read the Protegrity secret", True)

    print(f"== {sum(results)} passed, {len(results) - sum(results)} failed ==")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()

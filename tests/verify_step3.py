"""Step 3 verification (runs against real AWS as your admin profile).

Proves: no clear sensitive values in bronze, quarantine or logs; every event accounted for;
protected fields differ from the source; account tokens are deterministic (joins work).
Prints only PASS/FAIL lines and counts — never values.

Usage: python tests/verify_step3.py
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import boto3

REGION = "us-east-2"
SENSITIVE = ("ssn", "card_number", "account_number", "email", "phone")
PROTECTED = {
    "customer_created": ("ssn", "first_name", "last_name", "email", "phone", "street", "zip", "dob"),
    "account_opened": ("account_number", "card_number"),
    "transaction": ("account_number",),
}


def read_lines(s3, bucket, prefix):
    lines = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            body = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read().decode()
            lines += [l for l in body.splitlines() if l.strip()]
    return lines


def main(source="data/sample/events.jsonl", logfile="logs/protection.log"):
    account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    s3 = boto3.client("s3", region_name=REGION)
    src = [json.loads(l) for l in open(source)]
    src_by_id = {}
    for e in src:
        src_by_id.setdefault(e["event_id"], e)
    clear = {str(e["payload"][f]) for e in src for f in SENSITIVE
             if e["payload"].get(f) is not None and len(str(e["payload"][f])) >= 9}

    bronze = [json.loads(l) for l in read_lines(s3, f"lakehouse-bronze-{account}-{REGION}", "events/")]
    quarantine = [json.loads(l) for l in read_lines(s3, f"lakehouse-quarantine-{account}-{REGION}", "quarantine/")]
    log_text = Path(logfile).read_text() if Path(logfile).exists() else ""

    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}{('  (' + detail + ')') if detail else ''}")

    bronze_text = "\n".join(json.dumps(r) for r in bronze)
    q_text = "\n".join(json.dumps(r) for r in quarantine)
    check("no clear sensitive values in bronze", not any(v in bronze_text for v in clear),
          f"{len(bronze)} records scanned, {len(clear)} clear values checked")
    check("no clear sensitive values in quarantine", not any(v in q_text for v in clear),
          f"{len(quarantine)} records")
    check("no clear sensitive values in consumer log", not any(v in log_text for v in clear),
          f"{len(log_text.splitlines())} log lines")

    seen = {r["event_id"] for r in bronze} | {r["event_id"] for r in quarantine if r.get("event_id")}
    check("every source event is in bronze or quarantine", seen == set(src_by_id),
          f"source={len(src)} unique={len(src_by_id)} bronze={len(bronze)} quarantine={len(quarantine)}")

    changed = all(r["payload"][f] != src_by_id[r["event_id"]]["payload"][f]
                  for r in bronze for f in PROTECTED[r["event_type"]]
                  if src_by_id[r["event_id"]]["payload"].get(f) is not None)
    check("every protected field differs from its source value", changed)

    tokens_per_account = defaultdict(set)
    for r in bronze:
        if r["event_type"] in ("account_opened", "transaction"):
            tokens_per_account[src_by_id[r["event_id"]]["payload"]["account_number"]].add(r["payload"]["account_number"])
    check("account tokens are deterministic (accounts join to transactions)",
          all(len(t) == 1 for t in tokens_per_account.values()), f"{len(tokens_per_account)} accounts")

    customers = [r for r in bronze if r["event_type"] == "customer_created"]
    check("derived fields present on customers",
          all({"ssn_last4", "birth_year", "age_band"} <= set(r.get("derived", {})) for r in customers),
          f"{len(customers)} customers")

    print(f"== {sum(results)} passed, {len(results) - sum(results)} failed ==")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()

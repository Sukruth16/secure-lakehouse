"""Step 5B audit check: who invoked the detokenize Lambda, and does each call have an audit line?

Reads CloudTrail data events from the trail bucket (delivered ~5-15 min after the calls) and the
function's audit log lines. Prints caller ROLE, result and request id — no tokens, no values.
Usage: python -m tests.audit_check_step5 [hours_back]
"""
import gzip
import json
import sys
from datetime import datetime, timedelta, timezone

import boto3

REGION = "us-east-2"
FN = "lakehouse-detokenize"


def trail_invokes(s3, bucket, account, since):
    out = []
    day = since.date()
    while day <= datetime.now(timezone.utc).date():
        prefix = f"AWSLogs/{account}/CloudTrail/{REGION}/{day:%Y/%m/%d}/"
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                if obj["LastModified"] < since:
                    continue
                records = json.loads(gzip.decompress(s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read()))
                for r in records.get("Records", []):
                    if r.get("eventSource") == "lambda.amazonaws.com" and r.get("eventName") == "Invoke" \
                            and FN in json.dumps(r.get("resources", [])):
                        out.append(r)
        day += timedelta(days=1)
    return sorted(out, key=lambda r: r["eventTime"])


def audit_lines(logs, since):
    ids = {}
    for page in logs.get_paginator("filter_log_events").paginate(
            logGroupName=f"/aws/lambda/{FN}", startTime=int(since.timestamp() * 1000), filterPattern='"detokenize"'):
        for e in page["events"]:
            try:
                rec = json.loads(e["message"][e["message"].index("{"):])
                ids[rec["request_id"]] = rec["result"]
            except (ValueError, KeyError):
                continue
    return ids


def main():
    hours = float(sys.argv[1]) if len(sys.argv) > 1 else 2
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    s3, logs = boto3.client("s3", region_name=REGION), boto3.client("logs", region_name=REGION)
    invokes = trail_invokes(s3, f"lakehouse-cloudtrail-{account}-{REGION}", account, since)
    audited = audit_lines(logs, since)

    print(f"CloudTrail Invoke events for {FN} in the last {hours:g}h: {len(invokes)}")
    for r in invokes:
        who = r["userIdentity"].get("sessionContext", {}).get("sessionIssuer", {}).get("userName", "?")
        result = r.get("errorCode", "Allowed")
        rid = r.get("requestID", "")
        log_result = audited.get(rid, "-")
        print(f"  {r['eventTime']}  caller={who:<28} trail={result:<22} function_audit={log_result}")
    allowed = [r for r in invokes if "errorCode" not in r]
    linked = sum(r.get("requestID") in audited for r in allowed)
    print(f"allowed calls: {len(allowed)}, with a matching function audit line: {linked}")
    print(f"denied calls recorded by CloudTrail: {len(invokes) - len(allowed)} "
          "(IAM denials of Invoke were NOT recorded in our tests: see docs/threat-model.md)")


if __name__ == "__main__":
    main()

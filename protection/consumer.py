"""Step 3 — protection consumer: tokenize sensitive fields BEFORE anything is stored.

Reads raw events from Redpanda, validates the data contract, derives safe fields,
bulk-protects sensitive fields with Protegrity (protect-only user), writes tokens to
S3 bronze, and quarantines bad records WITHOUT storing their values. Fail-closed.

Usage: python -m protection.consumer --exit-when-idle
"""
import argparse
import json
import logging
import os
import re
import sys
import time
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timezone

import boto3
from confluent_kafka import Consumer, KafkaException

REGION = "us-east-2"
TOPIC = "banking.events.raw"
SECRET_ID = "lakehouse/protegrity-dev"  # this is the secret NAME, not its value  # nosec B105
PIPELINE_ROLE = "lakehouse-pipeline"
POLICY_USER = "admin"          # Protegrity demo user that can protect but not unprotect (smoke-tested)
PROTECT_OK = 6                 # Protegrity bulk protect success code

# field -> Protegrity data element (from docs/data-classification.md)
ELEMENTS = {
    "customer_created": {"ssn": "ssn", "first_name": "name", "last_name": "name", "email": "email",
                         "phone": "phone", "street": "address", "zip": "zipcode", "dob": "datetime"},
    "account_opened": {"account_number": "fpe_numeric", "card_number": "ccn"},
    "transaction": {"account_number": "fpe_numeric"},
}
ELEMENTS["customer_updated"] = ELEMENTS["customer_created"]   # Step 4: approved contract change (same fields)
CUSTOMER_TYPES = ("customer_created", "customer_updated")

log = logging.getLogger("protection")


# ---------------------------------------------------------------- sanitized logging
class RedactFilter(logging.Filter):
    """Defense in depth: even if a value slips into a log message, mask long digit runs and emails."""
    DIGITS = re.compile(r"\b\d{9,19}\b")
    EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

    def filter(self, record):
        msg = record.getMessage()
        msg = self.DIGITS.sub("[REDACTED-DIGITS]", msg)
        msg = self.EMAIL.sub("[REDACTED-EMAIL]", msg)
        record.msg, record.args = msg, ()
        return True


def setup_logging(path="logs/protection.log"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    log.setLevel(logging.INFO)
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(path)):
        h.setFormatter(fmt)
        h.addFilter(RedactFilter())
        log.addHandler(h)


# ---------------------------------------------------------------- contract + derivation
class QuarantineError(Exception):
    def __init__(self, reason, fields=()):
        super().__init__(reason)
        self.reason, self.fields = reason, list(fields)


def validate(event):
    """Data-contract checks (docs/data-contract.md). Raises QuarantineError with field NAMES only."""
    etype = event.get("event_type")
    p = event.get("payload")
    if etype not in ELEMENTS or not isinstance(p, dict):
        raise QuarantineError("UNKNOWN_EVENT_TYPE")
    if not event.get("event_id"):
        raise QuarantineError("MISSING_EVENT_ID")
    bad = []

    def digits(field, n):
        v = p.get(field)
        if not (isinstance(v, str) and len(v) == n and v.isdigit()):
            bad.append(field)

    if etype in CUSTOMER_TYPES:
        digits("ssn", 9)
        digits("phone", 10)
    if etype in ("account_opened", "transaction"):
        digits("account_number", 10)
    if etype == "account_opened":
        digits("card_number", 16)
    if etype == "transaction" and not isinstance(p.get("amount_cents"), int):
        bad.append("amount_cents")
    if bad:
        raise QuarantineError("CONTRACT_VIOLATION", bad)


def age_band(dob, today):
    age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    for lo, hi in [(18, 24), (25, 34), (35, 44), (45, 54), (55, 64)]:
        if lo <= age <= hi:
            return f"{lo}-{hi}"
    return "65+"


def derive(event, today):
    """Safe derived fields, computed from clear values BEFORE they are tokenized."""
    etype, p = event["event_type"], event["payload"]
    d = {}
    if etype in CUSTOMER_TYPES:
        dob = date.fromisoformat(p["dob"])
        d.update(ssn_last4=p["ssn"][-4:], phone_last4=p["phone"][-4:],
                 zip3=(p.get("zip") or "")[:3] or None,
                 email_domain=p["email"].split("@", 1)[1] if p.get("email") else None,
                 birth_year=dob.year, age_band=age_band(dob, today))
    elif etype == "account_opened":
        d.update(account_last4=p["account_number"][-4:], card_last4=p["card_number"][-4:])
    elif etype == "transaction":
        d.update(account_last4=p["account_number"][-4:])
    return d


# ---------------------------------------------------------------- protection
def protect_batch(session, events):
    """Bulk-protect all sensitive fields in the batch: ONE Protegrity call per data element.

    Returns (protected_events, failed) where failed maps event index -> field names.
    Any record with a failed field must be quarantined (fail-closed)."""
    work = defaultdict(list)                       # element -> [(event_idx, field, value)]
    for i, e in enumerate(events):
        for field, element in ELEMENTS[e["event_type"]].items():
            value = e["payload"].get(field)
            if value is not None:                  # nulls stay null (e.g. optional email)
                work[element].append((i, field, value))

    out = [dict(e, payload=dict(e["payload"])) for e in events]
    failed = defaultdict(list)
    for element, items in work.items():
        tokens, codes = session.protect([v for _, _, v in items], element)
        for (i, field, _), token, code in zip(items, tokens, codes):
            if code == PROTECT_OK and token is not None:
                out[i]["payload"][field] = token
            else:
                failed[i].append(field)
        if len(tokens) != len(items):              # defensive: missing results = failure
            for i, field, _ in items[len(tokens):]:
                failed[i].append(field)
    return out, dict(failed)


def protect_with_retry(session, events, attempts=4):
    """Retry transient service errors with backoff. If Protegrity stays down: stop WITHOUT committing
    offsets, so messages stay in the topic. Never write unprotected data (fail-closed)."""
    for attempt in range(1, attempts + 1):
        try:
            return protect_batch(session, events)
        except Exception as ex:                    # log the error TYPE only: messages may echo input
            log.warning("protegrity call failed attempt=%d/%d error_type=%s", attempt, attempts, type(ex).__name__)
            time.sleep(2 ** attempt)
    log.error("PROTEGRITY UNAVAILABLE: stopping without committing offsets (fail-closed)")
    raise SystemExit(2)


# ---------------------------------------------------------------- AWS
def pipeline_session():
    """Assume the least-privilege pipeline role (Step 2). Your admin login is used ONLY to assume it."""
    sts = boto3.client("sts", region_name=REGION)
    account = sts.get_caller_identity()["Account"]
    c = sts.assume_role(RoleArn=f"arn:aws:iam::{account}:role/{PIPELINE_ROLE}",
                        RoleSessionName="protection-consumer")["Credentials"]
    sess = boto3.Session(aws_access_key_id=c["AccessKeyId"], aws_secret_access_key=c["SecretAccessKey"],
                         aws_session_token=c["SessionToken"], region_name=REGION)
    return sess, account


def load_protegrity_creds(sess):
    """Fetch Protegrity credentials from Secrets Manager with the pipeline role (cloud pattern)."""
    secret = json.loads(sess.client("secretsmanager").get_secret_value(SecretId=SECRET_ID)["SecretString"])
    os.environ.update(DEV_EDITION_EMAIL=secret["email"], DEV_EDITION_PASSWORD=secret["password"],
                      DEV_EDITION_API_KEY=secret["api_key"], PTY_STATS="false")


def write_jsonl(s3, bucket, key, records):
    s3.put_object(Bucket=bucket, Key=key, Body="".join(json.dumps(r) + "\n" for r in records).encode())


# ---------------------------------------------------------------- main loop
def run(args):
    sess, account = pipeline_session()
    s3 = sess.client("s3")
    bronze = f"lakehouse-bronze-{account}-{REGION}"
    quarantine = f"lakehouse-quarantine-{account}-{REGION}"
    load_protegrity_creds(sess)

    from appython import Protector              # imported after credentials are in the environment
    session = Protector().create_session(POLICY_USER)

    consumer = Consumer({"bootstrap.servers": args.bootstrap, "group.id": args.group,
                         "auto.offset.reset": "earliest", "enable.auto.commit": False})
    consumer.subscribe([TOPIC])
    totals, idle = Counter(), 0
    log.info("consumer started topic=%s group=%s policy_user=%s", TOPIC, args.group, POLICY_USER)
    try:
        while True:
            msgs = consumer.consume(num_messages=args.batch, timeout=2.0)
            if not msgs:
                idle += 1
                if args.exit_when_idle and idle >= 3:
                    break
                continue
            idle = 0
            today = datetime.now(timezone.utc).date()
            now = datetime.now(timezone.utc).isoformat()
            valid, pointers, quarantined = [], [], []

            for m in msgs:
                if m.error():
                    raise KafkaException(m.error())
                ptr = {"topic": m.topic(), "partition": m.partition(), "offset": m.offset()}
                event = None
                try:
                    event = json.loads(m.value())
                    validate(event)
                    event["derived"] = derive(event, today)
                    valid.append(event)
                    pointers.append(ptr)
                except QuarantineError as q:
                    quarantined.append({"event_id": (event or {}).get("event_id"),
                                        "event_type": (event or {}).get("event_type"),
                                        "reason": q.reason, "fields": q.fields, "source": ptr})
                except (json.JSONDecodeError, UnicodeDecodeError):
                    quarantined.append({"event_id": None, "event_type": None,
                                        "reason": "INVALID_JSON", "fields": [], "source": ptr})

            protected, failed = protect_with_retry(session, valid) if valid else ([], {})

            by_partition = defaultdict(list)            # (event_type, dt) -> records
            for i, (event, ptr) in enumerate(zip(protected, pointers)):
                if i in failed:                          # fail-closed: pointer only, no values
                    quarantined.append({"event_id": event["event_id"], "event_type": event["event_type"],
                                        "reason": "PROTECTION_FAILED", "fields": failed[i], "source": ptr})
                    continue
                event["protection"] = {"policy_user": POLICY_USER, "protected_at": now,
                                       "protected_fields": sorted(ELEMENTS[event["event_type"]])}
                event["source"] = ptr
                by_partition[(event["event_type"], event["event_ts"][:10])].append(event)

            for (etype, dt), records in by_partition.items():
                write_jsonl(s3, bronze, f"events/event_type={etype}/dt={dt}/part-{uuid.uuid4().hex}.jsonl", records)
            if quarantined:
                for q in quarantined:
                    q["quarantined_at"] = now
                write_jsonl(s3, quarantine, f"quarantine/dt={today}/part-{uuid.uuid4().hex}.jsonl", quarantined)

            consumer.commit(asynchronous=False)          # only AFTER S3 writes succeeded (at-least-once)
            n_bronze = sum(len(r) for r in by_partition.values())
            totals.update(consumed=len(msgs), bronze=n_bronze, quarantined=len(quarantined))
            for q in quarantined:
                totals[f"reason:{q['reason']}"] += 1
            log.info("batch committed consumed=%d bronze=%d quarantined=%d", len(msgs), n_bronze, len(quarantined))
    finally:
        consumer.close()
        log.info("totals %s", dict(totals))


def main():
    p = argparse.ArgumentParser(description="Protection consumer (Step 3)")
    p.add_argument("--bootstrap", default="localhost:19092")
    p.add_argument("--group", default="protection-consumer")
    p.add_argument("--batch", type=int, default=200)
    p.add_argument("--exit-when-idle", action="store_true", help="stop after ~6s with no new messages")
    setup_logging()
    run(p.parse_args())


if __name__ == "__main__":
    main()

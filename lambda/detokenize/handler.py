"""Step 5B — detokenize service: the ONLY path from tokens back to clear values.

Who may call it is decided by IAM (only lakehouse-fraud-investigator has lambda:InvokeFunction).
What a call may do is decided here: case ID + justification required, allowlisted fields only,
at most 10 tokens. Every call writes one audit line with NO tokens and NO clear values.
WHO called is recorded by CloudTrail data events (the trail logs every Invoke with the caller's role).
"""
import json
import logging
import os
import re

import boto3

SECRET_ID = os.environ["SECRET_ID"]
UNPROTECT_OK = 8      # SDK bulk code. NOTE: it is stamped on every item when the HTTP call succeeds,
                      # so the real per-item signal is the value itself (None = not permitted).
MAX_TOKENS = 10

# field -> (Protegrity data element, Protegrity policy user that holds UNPROTECT on that element).
# Verified against the Dev Edition policy on 2026-12-12: ccn -> finance, fpe_numeric -> marketing.
# SSN is deliberately NOT detokenizable (no demo role may unprotect it); investigators use ssn_last4.
# Production: one dedicated Protegrity role for this service, granted only these elements.
FIELDS = {"card_number": ("ccn", "finance"), "account_number": ("fpe_numeric", "marketing")}
CASE_ID = re.compile(r"^CASE-\d{6}$")
ALLOWED_KEYS = {"case_id", "justification", "field", "tokens"}

log = logging.getLogger()
log.setLevel(logging.INFO)

# Cold start: credentials come from Secrets Manager into this process only (never env config, never logs).
_secret = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=SECRET_ID)["SecretString"])
os.environ.update(DEV_EDITION_EMAIL=_secret["email"], DEV_EDITION_PASSWORD=_secret["password"],
                  DEV_EDITION_API_KEY=_secret["api_key"], PTY_STATS="false")
del _secret
from appython import Protector  # noqa: E402  (imported after credentials are in the environment)

_protector = Protector()


def _redact(text):
    """Free-text justification may contain identifiers: mask digit runs and emails before logging."""
    text = re.sub(r"\d{4,}", "[DIGITS]", text)
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[EMAIL]", text)[:300]


def validate(event):
    """Reject anything outside the contract. Error messages never contain the submitted values."""
    if not isinstance(event, dict):
        raise ValueError("invalid request: body must be a JSON object")
    extra = set(event) - ALLOWED_KEYS
    if extra:
        raise ValueError(f"invalid request: unexpected keys {sorted(extra)}")
    if not CASE_ID.match(str(event.get("case_id", ""))):
        raise ValueError("invalid request: case_id must look like CASE-123456")
    just = event.get("justification")
    if not isinstance(just, str) or not 20 <= len(just.strip()) <= 500:
        raise ValueError("invalid request: justification must be 20-500 characters")
    if event.get("field") not in FIELDS:
        raise ValueError(f"invalid request: field must be one of {sorted(FIELDS)}")
    tokens = event.get("tokens")
    if not isinstance(tokens, list) or not 1 <= len(tokens) <= MAX_TOKENS:
        raise ValueError(f"invalid request: tokens must be a list of 1-{MAX_TOKENS} items")
    if not all(isinstance(t, str) and 1 <= len(t) <= 64 for t in tokens):
        raise ValueError("invalid request: each token must be a string of 1-64 characters")


def lambda_handler(event, context):
    rid = context.aws_request_id
    try:
        validate(event)
    except ValueError as e:
        log.warning(json.dumps({"audit": "detokenize", "request_id": rid, "result": "rejected", "reason": str(e)}))
        raise                                   # surfaces as FunctionError and counts in the Errors metric

    field, tokens = event["field"], event["tokens"]
    element, policy_user = FIELDS[field]
    session = _protector.create_session(policy_user)   # per call: Protegrity sessions expire after 15 min
    values, codes = session.unprotect(tokens, element)
    # Fail closed per item: no value, a non-success code, or the token echoed back (what an
    # unauthorized protect-only user receives) all count as "not revealed".
    out = [v if (v is not None and c == UNPROTECT_OK and v != t) else None
           for v, c, t in zip(values, codes, tokens)]

    log.info(json.dumps({
        "audit": "detokenize", "request_id": rid, "result": "ok",
        "case_id": event["case_id"], "field": field, "count": len(tokens),
        "failed": sum(v is None for v in out), "codes": sorted(set(codes)),
        "justification": _redact(event["justification"]),
    }))
    return {"case_id": event["case_id"], "field": field, "values": out, "request_id": rid}

"""Step 3 — protection rules, tested offline with a fake Protegrity session (no network)."""
import logging
from datetime import date

import pytest

from producer.generate import generate_events
from protection.consumer import (PROTECT_OK, QuarantineError, RedactFilter, age_band, derive,
                                 protect_batch, validate)


class FakeSession:
    """Mimics session.protect(list, element) -> (tokens, codes). Can fail chosen values."""
    def __init__(self, fail_values=()):
        self.fail_values, self.calls = set(fail_values), []

    def protect(self, values, element):
        self.calls.append((element, len(values)))
        tokens = [None if v in self.fail_values else f"tok-{element}-{abs(hash(v)) % 10**8}" for v in values]
        codes = tuple(1 if v in self.fail_values else PROTECT_OK for v in values)
        return tokens, codes


def _first(events, etype):
    return next(e for e in events if e["event_type"] == etype)


EVENTS = generate_events(customers=20, seed=11, bad_rate=0, dup_rate=0, null_rate=0)


def test_valid_events_pass_contract():
    for e in EVENTS:
        validate(e)


@pytest.mark.parametrize("field,value", [("ssn", ""), ("ssn", "12345"), ("ssn", None), ("ssn", 900123456)])
def test_bad_ssn_is_quarantined(field, value):
    e = _first(EVENTS, "customer_created")
    bad = dict(e, payload=dict(e["payload"], **{field: value}))
    with pytest.raises(QuarantineError) as q:
        validate(bad)
    assert q.value.reason == "CONTRACT_VIOLATION" and q.value.fields == ["ssn"]


def test_integer_account_number_is_quarantined():
    e = _first(EVENTS, "account_opened")
    bad = dict(e, payload=dict(e["payload"], account_number=int(e["payload"]["account_number"])))
    with pytest.raises(QuarantineError):
        validate(bad)


def test_derived_fields():
    e = _first(EVENTS, "customer_created")
    d = derive(e, date(2026, 12, 9))
    p = e["payload"]
    assert d["ssn_last4"] == p["ssn"][-4:] and d["birth_year"] == int(p["dob"][:4])
    assert d["email_domain"] == "example.com" and d["zip3"] == p["zip"][:3]


def test_age_band_boundaries():
    today = date(2026, 12, 9)
    assert age_band(date(2002, 12, 10), today) == "18-24"      # 23, birthday tomorrow
    assert age_band(date(2001, 12, 9), today) == "25-34"       # turns 25 today
    assert age_band(date(1950, 1, 1), today) == "65+"


def test_bulk_one_call_per_element_and_all_fields_tokenized():
    batch = EVENTS[:40]
    s = FakeSession()
    out, failed = protect_batch(s, batch)
    assert failed == {}
    elements = [c[0] for c in s.calls]
    assert len(elements) == len(set(elements)), "exactly one bulk call per data element"
    for src, prot in zip(batch, out):
        for field in ("ssn", "card_number", "account_number", "email"):
            if src["payload"].get(field) is not None:
                assert prot["payload"][field] != src["payload"][field]


def test_failed_field_marks_record_for_quarantine():
    batch = EVENTS[:10]
    target = _first(batch, "customer_created")["payload"]["ssn"]
    out, failed = protect_batch(FakeSession(fail_values={target}), batch)
    idx = next(i for i, e in enumerate(batch) if e["payload"].get("ssn") == target)
    assert failed == {idx: ["ssn"]}


def test_redact_filter_masks_digits_and_emails():
    rec = logging.LogRecord("t", logging.INFO, "", 0, "ssn=%s email=%s", ("900123456", "a.b@example.com"), None)
    RedactFilter().filter(rec)
    assert "900123456" not in rec.getMessage() and "example.com" not in rec.getMessage()


def test_customer_updated_uses_same_rules():
    e = _first(EVENTS, "customer_created")
    upd = dict(e, event_type="customer_updated")
    validate(upd)
    assert derive(upd, date(2026, 12, 9))["ssn_last4"] == e["payload"]["ssn"][-4:]
    out, failed = protect_batch(FakeSession(), [upd])
    assert failed == {} and out[0]["payload"]["ssn"] != e["payload"]["ssn"]


def test_unknown_event_type_is_quarantined():
    e = dict(_first(EVENTS, "customer_created"), event_type="loan_opened")
    with pytest.raises(QuarantineError) as q:
        validate(e)
    assert q.value.reason == "UNKNOWN_EVENT_TYPE"

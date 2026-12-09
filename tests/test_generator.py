"""Step 1 — the generator must honour the data contract."""
from producer.generate import generate_events, luhn_check_digit


def _payloads(events, etype):
    return [e["payload"] for e in events if e["event_type"] == etype]


def test_account_numbers_are_strings_with_leading_zeros():
    ev = generate_events(customers=300, seed=1, bad_rate=0, dup_rate=0)
    accts = [p["account_number"] for p in _payloads(ev, "account_opened")]
    assert all(isinstance(a, str) and len(a) == 10 and a.isdigit() for a in accts)
    assert any(a.startswith("0") for a in accts), "need leading-zero cases for token tests"


def test_ssns_are_synthetic_and_normalized():
    ev = generate_events(customers=200, seed=2, bad_rate=0)
    for p in _payloads(ev, "customer_created"):
        assert len(p["ssn"]) == 9 and p["ssn"].isdigit() and p["ssn"].startswith("9")


def test_cards_are_luhn_valid():
    ev = generate_events(customers=100, seed=3, bad_rate=0)
    for p in _payloads(ev, "account_opened"):
        c = p["card_number"]
        assert len(c) == 16 and luhn_check_digit(c[:-1]) == c[-1]


def test_emails_use_reserved_domain_or_null():
    ev = generate_events(customers=200, seed=4, null_rate=0.2)
    emails = [p["email"] for p in _payloads(ev, "customer_created")]
    assert any(e is None for e in emails)
    assert all(e is None or e.endswith("@example.com") for e in emails)


def test_money_is_integer_cents():
    ev = generate_events(customers=50, seed=5)
    assert all(isinstance(p["amount_cents"], int) for p in _payloads(ev, "transaction"))


def test_deterministic_with_same_seed():
    assert generate_events(customers=20, seed=7) == generate_events(customers=20, seed=7)


def test_edge_cases_present_for_downstream_steps():
    ev = generate_events(customers=300, seed=8, dup_rate=0.05, bad_rate=0.05)
    ids = [e["event_id"] for e in ev]
    assert len(ids) != len(set(ids)), "expected duplicate event_ids (Step 4 dedup)"
    bad_ssn = [p for p in _payloads(ev, "customer_created")
               if not (isinstance(p["ssn"], str) and len(p["ssn"]) == 9)]
    int_accts = [p for p in _payloads(ev, "account_opened") if isinstance(p["account_number"], int)]
    assert bad_ssn and int_accts, "expected quarantine cases (Step 3)"

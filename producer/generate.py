"""Synthetic banking event generator (Step 1). SYNTHETIC DATA ONLY.

Usage: python -m producer.generate --customers 50 --out data/sample/events.jsonl
"""
import argparse
import json
import random
import re
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from faker import Faker

SCHEMA_VERSION = "1.0"
MCCS = ["5411", "5812", "5541", "4111", "5999", "6011"]   # grocery, restaurant, fuel, transit, misc, ATM


def luhn_check_digit(partial: str) -> str:
    """Return the Luhn check digit for a number string (without its check digit)."""
    total = 0
    for i, ch in enumerate(reversed(partial)):
        d = int(ch)
        if i % 2 == 0:          # these positions get doubled once the check digit is appended
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


def fake_card(rng: random.Random) -> str:
    partial = "4000" + "".join(rng.choice("0123456789") for _ in range(11))
    return partial + luhn_check_digit(partial)


def fake_ssn(rng: random.Random) -> str:
    """9 digits, no dashes, area starting with 9 (never issued as an SSN)."""
    return f"9{rng.randint(0, 99):02d}{rng.randint(1, 99):02d}{rng.randint(1, 9999):04d}"


def fake_phone(rng: random.Random) -> str:
    return f"{rng.randint(200, 999)}{rng.randint(200, 999)}{rng.randint(0, 9999):04d}"


def generate_events(customers=50, accounts_per=2, txns_per=5, seed=42,
                    dup_rate=0.02, null_rate=0.05, bad_rate=0.01,
                    start=datetime(2026, 12, 1, tzinfo=timezone.utc)):
    rng = random.Random(seed)  # seeded on purpose: reproducible SYNTHETIC data, not security  # nosec B311
    Faker.seed(seed)
    fake = Faker("en_US")
    events = []
    clock = start

    def envelope(event_type, payload):
        nonlocal clock
        clock += timedelta(seconds=rng.randint(1, 120))
        return {
            "event_id": str(uuid.UUID(int=rng.getrandbits(128), version=4)),
            "event_type": event_type,
            "event_ts": clock.isoformat().replace("+00:00", "Z"),
            "schema_version": SCHEMA_VERSION,
            "payload": payload,
        }

    for n in range(1, customers + 1):
        first, last = fake.first_name(), fake.last_name()
        customer_id = f"C{n:07d}"
        handle = re.sub(r"[^a-z]", "", f"{first}.{last}".lower().replace(".", "x"))
        cust = {
            "customer_id": customer_id,
            "first_name": first,
            "last_name": last,
            "ssn": fake_ssn(rng),
            "dob": fake.date_of_birth(minimum_age=18, maximum_age=90).isoformat(),
            "email": f"{handle}{n}@example.com",
            "phone": fake_phone(rng),
            "street": fake.street_address(),
            "city": fake.city(),
            "state": fake.state_abbr(),
            "zip": fake.zipcode(),
        }
        if rng.random() < null_rate:
            cust["email"] = None                                   # allowed null
        if rng.random() < bad_rate:
            cust["ssn"] = rng.choice(["", "12345", None])          # contract violation -> quarantine
        events.append(envelope("customer_created", cust))

        for _ in range(accounts_per):
            acct_no = f"{rng.randint(0, 9_999_999_999):010d}"     # string, leading zeros possible
            acct = {
                "account_number": acct_no,
                "customer_id": customer_id,
                "account_type": rng.choice(["checking", "savings", "credit"]),
                "card_number": fake_card(rng),
                "opened_date": clock.date().isoformat(),
            }
            if rng.random() < bad_rate:
                acct["account_number"] = int(acct_no)             # type violation: zeros lost -> quarantine
            events.append(envelope("account_opened", acct))

            for _ in range(txns_per):
                txn = {
                    "txn_id": f"T{len(events):09d}",
                    "account_number": acct_no,
                    "amount_cents": rng.randint(100, 500_000),
                    "currency": "USD",
                    "merchant": fake.company(),
                    "mcc": rng.choice(MCCS),
                    "channel": rng.choice(["card_present", "online", "atm", "transfer"]),
                }
                events.append(envelope("transaction", txn))

    for e in list(events):                                         # late-arriving duplicates
        if rng.random() < dup_rate:
            events.append(dict(e))
    return events


def main():
    p = argparse.ArgumentParser(description="Generate synthetic banking events (JSON Lines).")
    p.add_argument("--customers", type=int, default=50)
    p.add_argument("--accounts-per", type=int, default=2)
    p.add_argument("--txns-per", type=int, default=5)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--out", default="data/sample/events.jsonl")
    args = p.parse_args()

    events = generate_events(args.customers, args.accounts_per, args.txns_per, args.seed)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")
    counts = Counter(e["event_type"] for e in events)
    print(f"wrote {len(events)} events to {out}: {dict(counts)}")   # counts only — never print PII


if __name__ == "__main__":
    main()


def generate_updates(base_events, n=5, seed=99, start=datetime(2026, 12, 5, tzinfo=timezone.utc)):
    """Step 4: address changes for n existing customers (event_type customer_updated) — feeds SCD2."""
    rng = random.Random(seed)  # seeded on purpose: reproducible SYNTHETIC data, not security  # nosec B311
    Faker.seed(seed)
    fake = Faker("en_US")
    customers = [e for e in base_events if e["event_type"] == "customer_created"
                 and isinstance(e["payload"].get("ssn"), str) and len(e["payload"]["ssn"]) == 9]
    unique = list({e["payload"]["customer_id"]: e for e in customers}.values())
    updates, clock = [], start
    for e in rng.sample(unique, n):
        clock += timedelta(minutes=rng.randint(5, 60))
        p = dict(e["payload"], street=fake.street_address(), city=fake.city(),
                 state=fake.state_abbr(), zip=fake.zipcode())
        updates.append({
            "event_id": str(uuid.UUID(int=rng.getrandbits(128), version=4)),
            "event_type": "customer_updated",
            "event_ts": clock.isoformat().replace("+00:00", "Z"),
            "schema_version": SCHEMA_VERSION,
            "payload": p,
        })
    return updates

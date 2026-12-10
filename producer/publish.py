"""Publish synthetic events to Redpanda (Step 3). Plays the 'application team'.

Usage: python -m producer.publish
"""
import argparse
import json
from collections import Counter

from confluent_kafka import Producer

from producer.generate import generate_events

TOPIC = "banking.events.raw"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--customers", type=int, default=50)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--bootstrap", default="localhost:19092")
    args = ap.parse_args()

    events = generate_events(customers=args.customers, seed=args.seed)
    p = Producer({"bootstrap.servers": args.bootstrap, "enable.idempotence": True, "acks": "all", "broker.address.family": "v4"})
    stats = Counter()

    def on_delivery(err, msg):
        stats["failed" if err else "delivered"] += 1

    for e in events:
        p.produce(TOPIC, key=e["event_id"].encode(), value=json.dumps(e).encode(), callback=on_delivery)
        p.poll(0)
    p.flush(30)
    print(f"published to {TOPIC}: {dict(stats)}  types={dict(Counter(e['event_type'] for e in events))}")


if __name__ == "__main__":
    main()

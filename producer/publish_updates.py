"""Step 4: publish 5 customer_updated events (address changes) for SCD2.

Usage: python -m producer.publish_updates
"""
import json
from collections import Counter

from confluent_kafka import Producer

from producer.generate import generate_events, generate_updates

TOPIC = "banking.events.raw"


def main():
    updates = generate_updates(generate_events(customers=50, seed=42))
    p = Producer({"bootstrap.servers": "localhost:19092", "enable.idempotence": True, "acks": "all",
                  "broker.address.family": "v4"})
    stats = Counter()

    def on_delivery(err, msg):
        stats["failed" if err else "delivered"] += 1

    for e in updates:
        p.produce(TOPIC, key=e["event_id"].encode(), value=json.dumps(e).encode(), callback=on_delivery)
        p.poll(0)
    p.flush(30)
    print(f"published {dict(stats)} customer_updated events for {[u['payload']['customer_id'] for u in updates]}")


if __name__ == "__main__":
    main()

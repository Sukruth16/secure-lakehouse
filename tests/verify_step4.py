"""Step 4 verification on the local lake (data/lake). Prints PASS/FAIL and counts only.

Usage: python -m tests.verify_step4
"""
import json
import sys

from pyspark.sql import Window
from pyspark.sql import functions as F

from producer.generate import generate_events, generate_updates
from spark.session import LAKE, spark_session

SENSITIVE = ("ssn", "card_number", "account_number", "email", "phone")


def main():
    spark = spark_session("verify_step4")
    silver = {t: spark.read.parquet(f"{LAKE}/silver/{t}") for t in ("customer_events", "accounts", "transactions")}
    gold = {t: spark.read.parquet(f"{LAKE}/gold/{t}")
            for t in ("dim_customer", "dim_account", "fact_transactions", "agg_daily_spend")}
    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        print(f"{'PASS' if ok else 'FAIL'}  {name}{('  (' + detail + ')') if detail else ''}")

    # 1-2 de-duplication
    dups = {t: df.count() - df.select("event_id").distinct().count() for t, df in silver.items()}
    check("silver has no duplicate event_ids", not any(dups.values()), str(dups))
    bronze_ids = {}
    for t, types in {"customer_events": ["customer_created", "customer_updated"],
                     "accounts": ["account_opened"], "transactions": ["transaction"]}.items():
        ids = None
        for et in types:
            try:
                df = spark.read.json(f"{LAKE}/bronze/events/event_type={et}").select("event_id")
            except Exception:
                continue
            ids = df if ids is None else ids.union(df)
        bronze_ids[t] = ids.distinct().count()
    silver_rows = {t: df.count() for t, df in silver.items()}
    check("silver rows == unique bronze events", silver_rows == bronze_ids, f"silver={silver_rows}")

    # 3-4 joins on token keys
    acct_tokens = silver["accounts"].select("account_token").distinct()
    orphans = silver["transactions"].join(acct_tokens, "account_token", "left_anti")
    n_orphans, orphan_accounts = orphans.count(), orphans.select("account_token").distinct().count()
    check("transactions join accounts on tokens (orphans only from the 1 quarantined account)",
          orphan_accounts <= 1, f"orphan txns={n_orphans} from {orphan_accounts} account token(s)")
    missing_cust = gold["dim_account"].join(gold["dim_customer"].select("customer_id").distinct(),
                                            "customer_id", "left_anti").count()
    check("every account joins to a customer", missing_cust == 0, f"missing={missing_cust}")

    # 5-9 SCD2
    dim = gold["dim_customer"]
    multi_current = dim.groupBy("customer_id").agg(F.sum(F.col("is_current").cast("int")).alias("c")).filter("c != 1").count()
    check("exactly one current version per customer", multi_current == 0)
    w = Window.partitionBy("customer_id").orderBy("version")
    gaps = (dim.withColumn("_next_from", F.lead("valid_from").over(w))
            .filter(F.col("_next_from").isNotNull() & (F.col("valid_to") != F.col("_next_from"))).count())
    check("version intervals are contiguous (valid_to == next valid_from)", gaps == 0)
    versions = dim.groupBy("customer_id").count()
    n_multi = versions.filter("count > 1").count()
    check("updated customers have history (2 versions)", n_multi == 5, f"customers with history={n_multi}")
    ssn_stable = dim.groupBy("customer_id").agg(F.countDistinct("ssn_token").alias("n")).filter("n != 1").count()
    check("ssn token stable across versions (deterministic join key)", ssn_stable == 0)
    street_changed = (dim.groupBy("customer_id").agg(F.countDistinct("street_token").alias("n"), F.count("*").alias("v"))
                      .filter("v > 1 AND n < 2").count())
    check("address change captured as a new token value", street_changed == 0)

    # 10 business-analyst table has no tokens
    token_cols = [c for c in gold["agg_daily_spend"].columns if "token" in c or c == "customer_id"]
    check("gold aggregate has no token or customer columns", not token_cols, f"columns={gold['agg_daily_spend'].columns}")

    # 11 no clear values anywhere in silver/gold
    base = [json.loads(l) for l in open("data/sample/events.jsonl")]
    src = base + generate_updates(generate_events())
    clear = {str(e["payload"][f]) for e in src for f in SENSITIVE
             if e["payload"].get(f) is not None and len(str(e["payload"][f])) >= 9}
    text = "\n".join(r.j for df in list(silver.values()) + list(gold.values())
                     for r in df.select(F.to_json(F.struct(*df.columns)).alias("j")).collect())
    check("no clear sensitive values in silver or gold", not any(v in text for v in clear),
          f"{len(clear)} clear values checked")

    spark.stop()
    print(f"== {sum(results)} passed, {len(results) - sum(results)} failed ==")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()

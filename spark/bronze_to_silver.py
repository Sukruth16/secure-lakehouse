"""Step 4a — bronze -> silver: flatten, type, de-duplicate on event_id, data-quality checks.

Input : data/lake/bronze/events/event_type=*/dt=*/part-*.jsonl   (tokens only)
Output: data/lake/silver/{customer_events,accounts,transactions}  (Parquet)
Usage : python -m spark.bronze_to_silver
"""
import os
import sys

from pyspark.sql import Window
from pyspark.sql import functions as F

from spark.session import LAKE, spark_session


def read_type(spark, etype):
    path = f"{LAKE}/bronze/events/event_type={etype}"
    return spark.read.json(path) if os.path.isdir(path) else None


def dedup(df):
    """Keep exactly one row per event_id (at-least-once delivery creates duplicates)."""
    w = Window.partitionBy("event_id").orderBy(F.col("source.offset").asc())
    return df.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")


def base_cols(df):
    return [F.col("event_id"), F.col("event_type"),
            F.to_timestamp("event_ts").alias("event_ts"), F.col("protection.protected_at").alias("protected_at")]


def main():
    spark = spark_session("bronze_to_silver")
    out, problems = {}, []

    frames = [d for d in (read_type(spark, "customer_created"), read_type(spark, "customer_updated")) if d is not None]
    cust = frames[0]
    for extra in frames[1:]:
        cust = cust.unionByName(extra, allowMissingColumns=True)
    out["customer_events"] = dedup(cust).select(
        *base_cols(cust), "payload.customer_id",
        F.col("payload.ssn").alias("ssn_token"), F.col("payload.first_name").alias("first_name_token"),
        F.col("payload.last_name").alias("last_name_token"), F.col("payload.email").alias("email_token"),
        F.col("payload.phone").alias("phone_token"), F.col("payload.street").alias("street_token"),
        F.col("payload.zip").alias("zip_token"), F.col("payload.dob").alias("dob_token"),
        "payload.city", "payload.state", "derived.ssn_last4", "derived.phone_last4", "derived.zip3",
        "derived.email_domain", "derived.birth_year", "derived.age_band")

    acct = read_type(spark, "account_opened")
    out["accounts"] = dedup(acct).select(
        *base_cols(acct), F.col("payload.account_number").alias("account_token"), "payload.customer_id",
        "payload.account_type", F.col("payload.card_number").alias("card_token"),
        F.to_date("payload.opened_date").alias("opened_date"), "derived.account_last4", "derived.card_last4")

    txn = read_type(spark, "transaction")
    out["transactions"] = dedup(txn).select(
        *base_cols(txn), "payload.txn_id", F.col("payload.account_number").alias("account_token"),
        F.col("payload.amount_cents").cast("long").alias("amount_cents"), "payload.currency",
        "payload.merchant", "payload.mcc", "payload.channel", "derived.account_last4")

    keys = {"customer_events": ["event_id", "customer_id", "ssn_token"],
            "accounts": ["event_id", "account_token", "customer_id"],
            "transactions": ["event_id", "txn_id", "account_token", "amount_cents"]}
    for name, df in out.items():
        df.write.mode("overwrite").parquet(f"{LAKE}/silver/{name}")
        df = spark.read.parquet(f"{LAKE}/silver/{name}")
        n = df.count()
        nulls = {k: df.filter(F.col(k).isNull()).count() for k in keys[name]}
        dups = n - df.select("event_id").distinct().count()
        print(f"silver.{name:<16} rows={n:<5} duplicate_event_ids={dups} null_keys={nulls}")
        if dups or any(nulls.values()):
            problems.append(name)

    spark.stop()
    if problems:
        sys.exit(f"DATA QUALITY FAILED: {problems}")


if __name__ == "__main__":
    main()

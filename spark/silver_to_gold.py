"""Step 4b — silver -> gold: SCD2 dim_customer on token keys, dim_account, fact_transactions, daily aggregate.

Usage: python -m spark.silver_to_gold
"""
from pyspark.sql import Window
from pyspark.sql import functions as F

from spark.session import LAKE, spark_session

# Attributes whose change creates a NEW customer version (type-2 history). Tokens are compared as-is:
# deterministic tokenization means "same token" == "same underlying value".
TRACKED = ["email_token", "phone_token", "street_token", "zip_token", "city", "state", "zip3"]
HIGH_DATE = "9999-12-31 00:00:00"   # open-ended valid_to for the current version


def scd2(events):
    """Build SCD type-2 history per customer_id from customer_created/customer_updated events."""
    w = Window.partitionBy("customer_id").orderBy("event_ts", "event_id")
    changed = (events
               .withColumn("_hash", F.sha2(F.concat_ws("||", *[F.coalesce(F.col(c).cast("string"), F.lit("<null>"))
                                                               for c in TRACKED]), 256))
               .withColumn("_prev", F.lag("_hash").over(w))
               .filter(F.col("_prev").isNull() | (F.col("_prev") != F.col("_hash"))))   # drop no-op updates
    return (changed
            .withColumn("version", F.row_number().over(w))
            .withColumn("valid_from", F.col("event_ts"))
            .withColumn("valid_to", F.coalesce(F.lead("event_ts").over(w), F.lit(HIGH_DATE).cast("timestamp")))
            .withColumn("is_current", F.col("valid_to") == F.lit(HIGH_DATE).cast("timestamp"))
            .withColumn("customer_sk", F.sha2(F.concat_ws("|", "customer_id", "version"), 256))
            .drop("_hash", "_prev", "event_type", "protected_at"))


def main():
    spark = spark_session("silver_to_gold")
    events = spark.read.parquet(f"{LAKE}/silver/customer_events")
    accounts = spark.read.parquet(f"{LAKE}/silver/accounts")
    txns = spark.read.parquet(f"{LAKE}/silver/transactions")

    dim_customer = scd2(events)
    dim_account = accounts.select("account_token", "customer_id", "account_type", "card_token",
                                  "opened_date", "account_last4", "card_last4")
    fact = (txns.alias("t")
            .join(dim_account.select("account_token", "customer_id").alias("a"), "account_token", "left")
            .select("t.txn_id", "t.event_ts", F.to_date("t.event_ts").alias("dt"), "account_token",
                    "a.customer_id", "t.amount_cents", "t.currency", "t.mcc", "t.channel",
                    F.col("a.customer_id").isNotNull().alias("account_known")))
    agg = (fact.groupBy("dt", "channel", "mcc")
           .agg(F.count("*").alias("txn_count"), F.sum("amount_cents").alias("total_amount_cents"),
                F.round(F.avg("amount_cents"), 0).cast("long").alias("avg_amount_cents")))

    # Step 5: per-persona serving tables (current customer versions only). Each exposes ONLY the columns
    # that persona may see (docs/access-matrix.md); IAM + Glue grants then decide who can query which table.
    current = dim_customer.filter("is_current")
    serving = {
        "serving_analyst_customer": current.select("customer_id", "ssn_token", "email_domain", "phone_last4",
                                                   "birth_year", "city", "state", "zip3"),
        "serving_ds_customer": current.select("customer_id", "ssn_token", "age_band", "zip3", "state"),
        "serving_support_customer": current.select("customer_id", "ssn_last4", "phone_last4", "city", "state"),
        "serving_support_account": dim_account.select("customer_id", "account_type", "account_last4", "card_last4"),
    }

    tables = {"dim_customer": dim_customer, "dim_account": dim_account,
              "fact_transactions": fact, "agg_daily_spend": agg}
    tables.update(serving)
    for name, df in tables.items():
        df.write.mode("overwrite").parquet(f"{LAKE}/gold/{name}")
        print(f"gold.{name:<18} rows={spark.read.parquet(f'{LAKE}/gold/{name}').count()}")
    spark.stop()


if __name__ == "__main__":
    main()

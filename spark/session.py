"""Shared Spark session + local lake paths (Step 4)."""
from pyspark.sql import SparkSession

LAKE = "data/lake"


def spark_session(app):
    return quiet(SparkSession.builder.appName(app)
            .master("local[*]")
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.shuffle.partitions", "4")
            .config("spark.ui.enabled", "false")
            .config("spark.ui.showConsoleProgress", "false")
            .getOrCreate())


def quiet(spark):
    spark.sparkContext.setLogLevel("ERROR")
    return spark

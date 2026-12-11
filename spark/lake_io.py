"""Move data between S3 and the local lake AS the lakehouse-data-engineer role (Step 4).

Usage:
  python -m spark.lake_io download-bronze      # S3 bronze  -> data/lake/bronze
  python -m spark.lake_io upload silver        # data/lake/silver -> s3://lakehouse-silver-.../tables/
  python -m spark.lake_io upload gold          # data/lake/gold   -> s3://lakehouse-gold-.../tables/
"""
import argparse
import shutil
from pathlib import Path

import boto3

from spark.session import LAKE

REGION = "us-east-2"
ROLE = "lakehouse-data-engineer"


def role_session():
    """Assume the data-engineer persona. Your admin login is used ONLY to assume it."""
    sts = boto3.client("sts", region_name=REGION)
    account = sts.get_caller_identity()["Account"]
    c = sts.assume_role(RoleArn=f"arn:aws:iam::{account}:role/{ROLE}", RoleSessionName="spark-lake-io")["Credentials"]
    sess = boto3.Session(aws_access_key_id=c["AccessKeyId"], aws_secret_access_key=c["SecretAccessKey"],
                         aws_session_token=c["SessionToken"], region_name=REGION)
    return sess.client("s3"), account


def download_prefix(s3, bucket, prefix, dest):
    n = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            path = Path(dest) / obj["Key"]
            path.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, obj["Key"], str(path))
            n += 1
    return n


def replace_prefix(s3, local_dir, bucket, prefix):
    """Overwrite semantics: delete the old objects under prefix, then upload (versioning keeps history)."""
    old = [{"Key": o["Key"]} for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
           for o in page.get("Contents", [])]
    for i in range(0, len(old), 1000):
        s3.delete_objects(Bucket=bucket, Delete={"Objects": old[i:i + 1000], "Quiet": True})
    n = 0
    for path in sorted(Path(local_dir).rglob("*")):
        if path.is_file() and not path.name.endswith(".crc"):
            s3.upload_file(str(path), bucket, f"{prefix}{path.relative_to(local_dir).as_posix()}")
            n += 1
    return len(old), n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["download-bronze", "upload"])
    ap.add_argument("zone", nargs="?", choices=["silver", "gold"])
    args = ap.parse_args()
    s3, account = role_session()
    if args.action == "download-bronze":
        shutil.rmtree(f"{LAKE}/bronze", ignore_errors=True)
        n = download_prefix(s3, f"lakehouse-bronze-{account}-{REGION}", "events/", f"{LAKE}/bronze")
        print(f"downloaded {n} bronze files as {ROLE}")
    else:
        deleted, uploaded = replace_prefix(s3, f"{LAKE}/{args.zone}", f"lakehouse-{args.zone}-{account}-{REGION}", "tables/")
        print(f"{args.zone}: replaced {deleted} old objects, uploaded {uploaded} files as {ROLE}")


if __name__ == "__main__":
    main()

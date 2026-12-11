#!/usr/bin/env bash
# Step 4 persona tests: data engineer, analyst and pipeline vs real silver/gold. Never prints data or secrets.
set -uo pipefail
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REGION=us-east-2
SUFFIX="${ACCOUNT_ID}-${REGION}"
BRONZE="lakehouse-bronze-${SUFFIX}"; SILVER="lakehouse-silver-${SUFFIX}"
GOLD="lakehouse-gold-${SUFFIX}"; QUAR="lakehouse-quarantine-${SUFFIX}"
SECRET="lakehouse/protegrity-dev"
pass=0; fail=0

as_role() {
  local role=$1; shift
  local creds
  creds=$(aws sts assume-role --role-arn "arn:aws:iam::${ACCOUNT_ID}:role/${role}" \
          --role-session-name persona-test --query Credentials --output json) || return 99
  AWS_ACCESS_KEY_ID=$(jq -r .AccessKeyId <<<"$creds") \
  AWS_SECRET_ACCESS_KEY=$(jq -r .SecretAccessKey <<<"$creds") \
  AWS_SESSION_TOKEN=$(jq -r .SessionToken <<<"$creds") \
  "$@" >/dev/null 2>&1
}

expect() {
  local want=$1 desc=$2; shift 2
  local got=deny
  as_role "$@" && got=allow
  if [[ $got == "$want" ]]; then echo "PASS  $desc (expected $want)"; pass=$((pass+1))
  else echo "FAIL  $desc (expected $want, got $got)"; fail=$((fail+1)); fi
}

BRONZE_KEY=$(aws s3 ls "s3://${BRONZE}/events/" --recursive | head -1 | awk '{print $4}')
GOLD_KEY=$(aws s3 ls "s3://${GOLD}/tables/agg_daily_spend/" --recursive | grep parquet | head -1 | awk '{print $4}')
echo "probe" > /tmp/de-probe.txt

echo "== data engineer =="
expect allow "DE reads bronze"              lakehouse-data-engineer aws s3 cp "s3://${BRONZE}/${BRONZE_KEY}" -
expect deny  "DE writes bronze"             lakehouse-data-engineer aws s3 cp /tmp/de-probe.txt "s3://${BRONZE}/de-probe.txt"
expect allow "DE writes silver"             lakehouse-data-engineer aws s3 cp /tmp/de-probe.txt "s3://${SILVER}/de-probe.txt"
expect deny  "DE lists quarantine"          lakehouse-data-engineer aws s3 ls "s3://${QUAR}/"
expect deny  "DE reads Protegrity secret"   lakehouse-data-engineer aws secretsmanager get-secret-value --secret-id "$SECRET" --region "$REGION"
echo "== data analyst =="
expect allow "analyst reads gold table"     lakehouse-data-analyst  aws s3 cp "s3://${GOLD}/${GOLD_KEY}" -
expect deny  "analyst lists silver"         lakehouse-data-analyst  aws s3 ls "s3://${SILVER}/tables/"
echo "== pipeline =="
expect deny  "pipeline lists silver"        lakehouse-pipeline      aws s3 ls "s3://${SILVER}/tables/"

aws s3 rm "s3://${SILVER}/de-probe.txt" >/dev/null 2>&1
rm -f /tmp/de-probe.txt
echo "== ${pass} passed, ${fail} failed =="
[[ $fail -eq 0 ]]

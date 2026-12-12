#!/usr/bin/env bash
# Step 2 persona tests: assume each role and check expected ALLOW / DENY. Never prints data or secrets.
set -uo pipefail
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REGION=us-east-2
SUFFIX="${ACCOUNT_ID}-${REGION}"
BRONZE="lakehouse-bronze-${SUFFIX}"
GOLD="lakehouse-gold-${SUFFIX}"
SECRET="lakehouse/protegrity-dev"
pass=0; fail=0

as_role() {   # as_role <role> <command...>  -> exit 0 if allowed
  local role=$1; shift
  local creds
  creds=$(aws sts assume-role --role-arn "arn:aws:iam::${ACCOUNT_ID}:role/${role}" \
          --role-session-name persona-test --query Credentials --output json) || return 99
  AWS_ACCESS_KEY_ID=$(jq -r .AccessKeyId <<<"$creds") \
  AWS_SECRET_ACCESS_KEY=$(jq -r .SecretAccessKey <<<"$creds") \
  AWS_SESSION_TOKEN=$(jq -r .SessionToken <<<"$creds") \
  "$@" >/dev/null 2>&1
}

expect() {    # expect allow|deny "<description>" <role> <command...>
  local want=$1 desc=$2; shift 2
  local got=deny
  as_role "$@" && got=allow
  if [[ $got == "$want" ]]; then echo "PASS  $desc (expected $want)"; pass=$((pass+1))
  else echo "FAIL  $desc (expected $want, got $got)"; fail=$((fail+1)); fi
}

# Setup (as admin): one test object in gold, one local file to upload
echo "persona test object" > /tmp/persona-test.txt
aws s3 cp /tmp/persona-test.txt "s3://${GOLD}/persona-test.txt" >/dev/null

echo "== pipeline (protect-only writer) =="
expect allow "pipeline writes bronze"            lakehouse-pipeline aws s3 cp /tmp/persona-test.txt "s3://${BRONZE}/persona-test.txt"
expect deny  "pipeline reads bronze"             lakehouse-pipeline aws s3 cp "s3://${BRONZE}/persona-test.txt" -
expect deny  "pipeline writes gold"              lakehouse-pipeline aws s3 cp /tmp/persona-test.txt "s3://${GOLD}/pipeline.txt"
expect allow "pipeline reads Protegrity secret"  lakehouse-pipeline aws secretsmanager get-secret-value --secret-id "$SECRET" --region "$REGION"

echo "== data analyst (gold reader) =="
expect deny  "analyst reads ANY gold object (Step 5: tables only)"              lakehouse-data-analyst aws s3 cp "s3://${GOLD}/persona-test.txt" -
expect deny  "analyst reads bronze"              lakehouse-data-analyst aws s3 cp "s3://${BRONZE}/persona-test.txt" -
expect deny  "analyst writes bronze"             lakehouse-data-analyst aws s3 cp /tmp/persona-test.txt "s3://${BRONZE}/analyst.txt"
expect deny  "analyst reads Protegrity secret"   lakehouse-data-analyst aws secretsmanager get-secret-value --secret-id "$SECRET" --region "$REGION"

echo "== bucket policy (applies to everyone, even admin) =="
if aws s3api head-object --bucket "$GOLD" --key persona-test.txt \
     --endpoint-url "http://s3.${REGION}.amazonaws.com" >/dev/null 2>&1; then
  echo "FAIL  plain HTTP request allowed"; fail=$((fail+1))
else
  echo "PASS  plain HTTP request denied (TLS-only policy)"; pass=$((pass+1))
fi

# Cleanup test objects (as admin)
aws s3 rm "s3://${GOLD}/persona-test.txt" >/dev/null
aws s3 rm "s3://${BRONZE}/persona-test.txt" >/dev/null 2>&1
rm -f /tmp/persona-test.txt
echo "== ${pass} passed, ${fail} failed =="
[[ $fail -eq 0 ]]

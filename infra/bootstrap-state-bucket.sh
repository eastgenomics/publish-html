#!/bin/bash
# Create the S3 bucket that holds Terraform state for account 380277572095 (shared by
# binfx projects; each project uses its own key).
#
# If the bucket already exists, nothing is changed: the script only checks the settings
# Terraform state relies on (versioning, Block Public Access, default encryption, TLS-only
# policy) and reports any that are missing, e.g. after an interrupted first run. The bucket is shared, so its lifecycle rules and policy are never
# overwritten here.
#
#   unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
#   AWS_PROFILE=binfx-web-admin infra/bootstrap-state-bucket.sh
set -euo pipefail

ACCOUNT=380277572095
REGION=eu-west-2
BUCKET="binfx-terraform-state-${ACCOUNT}"

actual=$(aws sts get-caller-identity --query Account --output text)
if [ "${actual}" != "${ACCOUNT}" ]; then
    echo "ERROR: credentials are for account ${actual}, expected ${ACCOUNT}" >&2
    exit 1
fi

if aws s3api head-bucket --bucket "${BUCKET}" >/dev/null 2>&1; then
    echo "Bucket ${BUCKET} exists; checking it (no changes are made to a shared bucket)"
    problems=0
    [ "$(aws s3api get-bucket-versioning --bucket "${BUCKET}" --query Status --output text)" = Enabled ] \
        || { echo "MISSING: versioning is not enabled"; problems=1; }
    pab=$(aws s3api get-public-access-block --bucket "${BUCKET}" --query \
        'PublicAccessBlockConfiguration.[BlockPublicAcls,IgnorePublicAcls,BlockPublicPolicy,RestrictPublicBuckets]' \
        --output text 2>/dev/null || echo none)
    [ "${pab}" = "True	True	True	True" ] || { echo "MISSING: Block Public Access is not fully on (${pab})"; problems=1; }
    aws s3api get-bucket-encryption --bucket "${BUCKET}" >/dev/null 2>&1 \
        || { echo "MISSING: default encryption"; problems=1; }
    # Parsed, not grepped: the key alone could match an Allow or a narrowed Deny.
    aws s3api get-bucket-policy --bucket "${BUCKET}" --query Policy --output text 2>/dev/null \
        | python3 "$(dirname "$0")/check_tls_policy.py" "${BUCKET}" \
        || { echo "MISSING: bucket policy denying all non-TLS access to the bucket and its objects"; problems=1; }
    if [ "${problems}" -ne 0 ]; then
        echo "ERROR: fix the settings above by hand (the bucket is shared; review before changing)" >&2
        exit 1
    fi
    echo "OK: s3://${BUCKET} is versioned, private, encrypted and TLS-only"
    exit 0
fi

aws s3api create-bucket --bucket "${BUCKET}" --region "${REGION}" \
    --create-bucket-configuration "LocationConstraint=${REGION}" \
    --object-ownership BucketOwnerEnforced >/dev/null
echo "Created ${BUCKET}"

aws s3api put-public-access-block --bucket "${BUCKET}" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

# Versioning: every state write is kept, so a bad apply or a corrupt state can be rolled back.
aws s3api put-bucket-versioning --bucket "${BUCKET}" --versioning-configuration Status=Enabled

aws s3api put-bucket-encryption --bucket "${BUCKET}" --server-side-encryption-configuration \
    '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'

aws s3api put-bucket-lifecycle-configuration --bucket "${BUCKET}" --lifecycle-configuration '{
  "Rules": [{
    "ID": "expire-old-state-versions",
    "Status": "Enabled",
    "Filter": {},
    "NoncurrentVersionExpiration": {"NoncurrentDays": 365, "NewerNoncurrentVersions": 20},
    "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}
  }]
}'

aws s3api put-bucket-policy --bucket "${BUCKET}" --policy "{
  \"Version\": \"2012-10-17\",
  \"Statement\": [{
    \"Sid\": \"DenyInsecureTransport\",
    \"Effect\": \"Deny\",
    \"Principal\": \"*\",
    \"Action\": \"s3:*\",
    \"Resource\": [\"arn:aws:s3:::${BUCKET}\", \"arn:aws:s3:::${BUCKET}/*\"],
    \"Condition\": {\"Bool\": {\"aws:SecureTransport\": \"false\"}}
  }]
}"

aws s3api put-bucket-tagging --bucket "${BUCKET}" --tagging \
    'TagSet=[{Key=Purpose,Value=terraform-state},{Key=ManagedBy,Value=infra/bootstrap-state-bucket.sh},{Key=Repo,Value=eastgenomics/eggd_publish_html}]'

echo "Done: s3://${BUCKET} (${REGION}) — private, versioned, SSE-S3, TLS-only"

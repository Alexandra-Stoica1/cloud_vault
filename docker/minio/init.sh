#!/bin/sh
# Prepares MinIO for the API. Every step can run again without changing the result.
# The "local" alias comes from MC_HOST_local (see docker-compose.yml).
set -eu

# Wait for the server: it may still be starting when this container runs.
attempts=0
until mc ready local >/dev/null 2>&1; do
  attempts=$((attempts + 1))
  if [ "$attempts" -ge 30 ]; then
    echo "MinIO did not become ready." >&2
    exit 1
  fi
  sleep 2
done

# Private bucket: files are only reachable through presigned URLs.
mc mb --ignore-existing "local/$S3_BUCKET"
mc anonymous set none "local/$S3_BUCKET"

# Objects in uploads/ belong to uploads that were never confirmed: delete them after a day.
cat > /tmp/lifecycle.json <<EOF
{
  "Rules": [
    {
      "ID": "expire-unconfirmed-uploads",
      "Status": "Enabled",
      "Filter": { "Prefix": "uploads/" },
      "Expiration": { "Days": 1 }
    }
  ]
}
EOF
mc ilm import "local/$S3_BUCKET" < /tmp/lifecycle.json

# The API does not use the root user: its own user can only work with this bucket.
cat > /tmp/app-policy.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListTheBucket",
      "Effect": "Allow",
      "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
      "Resource": ["arn:aws:s3:::$S3_BUCKET"]
    },
    {
      "Sid": "ReadWriteDeleteObjects",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": ["arn:aws:s3:::$S3_BUCKET/*"]
    }
  ]
}
EOF
mc admin user add local "$S3_ACCESS_KEY" "$S3_SECRET_KEY"
mc admin policy create local cloudvault-app /tmp/app-policy.json
# Fails when the policy is already attached, which is fine on a second run.
mc admin policy attach local cloudvault-app --user "$S3_ACCESS_KEY" || true

echo "MinIO is ready: bucket '$S3_BUCKET', user '$S3_ACCESS_KEY'."
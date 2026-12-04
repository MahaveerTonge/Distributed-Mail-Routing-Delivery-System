#!/bin/bash
set -e

echo "Bootstrapping LocalStack SQS and DynamoDB..."

# 1. Create Dead-Letter Queue (DLQ)
awslocal sqs create-queue --queue-name mail-dlq
DLQ_ARN=$(awslocal sqs get-queue-attributes \
  --queue-url http://localhost:4566/000000000000/mail-dlq \
  --attribute-names QueueArn \
  --query 'Attributes.QueueArn' \
  --output text)

# 2. Create Main Queue with RedrivePolicy -> DLQ after 3 failed attempts
awslocal sqs create-queue \
  --queue-name mail-main-queue \
  --attributes "{
    \"VisibilityTimeout\": \"15\",
    \"RedrivePolicy\": \"{\\\"deadLetterTargetArn\\\":\\\"${DLQ_ARN}\\\",\\\"maxReceiveCount\\\":\\\"3\\\"}\"
  }"

# 3. Create DynamoDB State Store
awslocal dynamodb create-table \
  --table-name mail-messages \
  --attribute-definitions AttributeName=message_id,AttributeType=S \
  --key-schema AttributeName=message_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

echo "LocalStack bootstrap complete."
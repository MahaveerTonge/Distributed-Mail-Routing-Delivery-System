#!/bin/bash
set -euo pipefail

AWS_REGION="${AWS_REGION:-us-east-1}"
PROJECT_NAME="${PROJECT_NAME:-mail-router}"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
ECR_REGISTRY="${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

echo "Logging into ECR (${ECR_REGISTRY})..."
aws ecr get-login-password --region "${AWS_REGION}" | \
  docker login --username AWS --password-stdin "${ECR_REGISTRY}"

for svc in edge-ingestion delivery-worker mock-smtp ai-classifier; do
  IMAGE="${ECR_REGISTRY}/${PROJECT_NAME}/${svc}:latest"
  echo "Building & pushing ${IMAGE} (linux/amd64)..."
  docker buildx build \
    --platform linux/amd64 \
    -f "services/${svc}/Dockerfile" \
    -t "${IMAGE}" \
    --push .
done

echo "All 4 images pushed successfully!"ß
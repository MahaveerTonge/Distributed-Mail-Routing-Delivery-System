data "aws_caller_identity" "current" {}

# Learner Lab prohibits iam:CreateRole — always reuse existing LabRole
data "aws_iam_role" "lab_role" {
  name = "LabRole"
}

data "aws_vpc" "default" {
  default = true
}

# Filter to us-east-1a..d to avoid us-east-1e ALB/Fargate availability issues
data "aws_subnets" "public" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }

  filter {
    name   = "availability-zone"
    values = ["us-east-1a", "us-east-1b", "us-east-1c", "us-east-1d"]
  }
}
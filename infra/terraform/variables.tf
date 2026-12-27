variable "aws_region" {
  description = "AWS region for deployment"
  type        = string
  default     = "ap-south-1"
}

variable "project_name" {
  description = "Project prefix for resource naming"
  type        = string
  default     = "thelaw"
}

variable "environment" {
  description = "Deployment environment (dev, staging, prod)"
  type        = string
  default     = "prod"
}

variable "retention_days" {
  description = "Document retention period before automatic expiration"
  type        = number
  default     = 90
}

variable "vpc_cidr" {
  description = "CIDR block for isolated application VPC"
  type        = string
  default     = "10.20.0.0/16"
}

variable "db_username" {
  description = "Master username for encrypted RDS PostgreSQL (password generated in Secrets Manager)"
  type        = string
  default     = "thelaw_app"
}

variable "enable_rds" {
  description = "Set true only when deploying RDS PostgreSQL"
  type        = bool
  default     = false
}

variable "enable_waf" {
  description = "Enable AWS WAFv2 Web ACL (associate with ALB/API Gateway)"
  type        = bool
  default     = true
}

variable "alarm_email" {
  description = "Optional SNS email for CloudWatch security alarms"
  type        = string
  default     = ""
}

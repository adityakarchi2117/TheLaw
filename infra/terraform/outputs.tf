output "documents_bucket_name" {
  description = "Private encrypted S3 bucket for tenant documents"
  value       = aws_s3_bucket.documents.id
}

output "kms_key_arn" {
  description = "Customer-managed KMS key ARN"
  value       = aws_kms_key.data.arn
}

output "app_iam_role_arn" {
  description = "Least-privilege application IAM role ARN"
  value       = aws_iam_role.app.arn
}

output "secrets_manager_arn" {
  description = "Secrets Manager container ARN (populate JSON secret out-of-band)"
  value       = aws_secretsmanager_secret.app.arn
}

output "security_alerts_topic_arn" {
  description = "SNS topic ARN for CloudWatch security alarms"
  value       = aws_sns_topic.security_alerts.arn
}

output "cloudtrail_arn" {
  description = "CloudTrail trail ARN"
  value       = aws_cloudtrail.main.arn
}

output "cluster_name" {
  value = module.eks.cluster_name
}

output "kubeconfig_command" {
  value = "aws eks update-kubeconfig --region ${var.region} --name ${module.eks.cluster_name}"
}

output "ecr_registry" {
  description = "Set as the ECR_REGISTRY value when deploying manifests"
  value       = "${data.aws_caller_identity.me.account_id}.dkr.ecr.${var.region}.amazonaws.com"
}

output "notification_url" {
  description = "Put this in k8s/configmap.yaml as NOTIFICATION_URL"
  value       = "${aws_apigatewayv2_api.notify.api_endpoint}/notify"
}

output "github_actions_role_arn" {
  description = "Save as the AWS_ROLE_ARN secret in GitHub"
  value       = aws_iam_role.github.arn
}

variable "region" {
  description = "AWS region. ap-south-1 is Mumbai, closest to Indian users."
  type        = string
  default     = "ap-south-1"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "cluster_name" {
  type    = string
  default = "cloudcart"
}

variable "cluster_version" {
  description = "EKS Kubernetes version. Check `aws eks describe-cluster-versions` for what is supported today."
  type        = string
  default     = "1.33"
}

variable "node_instance_types" {
  type    = list(string)
  default = ["t3.small"]
}

variable "use_spot" {
  description = "Spot nodes are roughly 60-70% cheaper. Fine for a demo, switch to false for production."
  type        = bool
  default     = false
}

variable "node_min_size" {
  default = 1
}


variable "node_max_size" {
  default = 2
}


variable "node_desired_size" {
  default = 1
}

variable "github_repo" {
  description = "owner/repo allowed to deploy from GitHub Actions, e.g. ravimore/cloudcart"
  type        = string
  default     = "your-github-username/cloudcart"
}

variable "create_github_oidc_provider" {
  description = "Set to false if your AWS account already has the GitHub OIDC provider."
  type        = bool
  default     = true
}

variable "alert_email" {
  description = "Gets CloudWatch alarm and budget emails. Leave empty to skip."
  type        = string
  default     = ""
}

variable "monthly_budget_usd" {
  type    = number
  default = 100
}

variable "notify_token" {
  description = "Shared secret between the order service and the notification Lambda. Must match NOTIFY_TOKEN in k8s/secret.yaml."
  type        = string
  sensitive   = true
  default     = "change-me-notify-token"
}

variable "ses_sender" {
  description = "Verified SES sender address. Empty means the Lambda only writes to CloudWatch Logs."
  type        = string
  default     = ""
}

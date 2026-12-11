terraform {
  required_version = ">= 1.9.0"

  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 5.80" }
    archive = { source = "hashicorp/archive", version = "~> 2.6" }
  }

  # Keep state safe once you are past the first experiment: create an S3 bucket
  # (versioned) + DynamoDB lock table, then uncomment.
  # backend "s3" {
  #   bucket         = "your-tfstate-bucket"
  #   key            = "cloudcart/terraform.tfstate"
  #   region         = "ap-south-1"
  #   dynamodb_table = "your-tf-locks"
  #   encrypt        = true
  # }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "cloudcart"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

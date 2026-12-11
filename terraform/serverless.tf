# Notification path: order-service -> API Gateway (HTTP API) -> Lambda -> CloudWatch Logs / SES

locals {
  fn_name = "${var.cluster_name}-notification"
}

data "archive_file" "notify" {
  type        = "zip"
  source_dir  = "${path.module}/../lambda/notification"
  output_path = "${path.module}/build/notification.zip"
}

resource "aws_iam_role" "lambda" {
  name = "${local.fn_name}-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_logs" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "lambda_ses" {
  name = "send-email"
  role = aws_iam_role.lambda.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["ses:SendEmail"], Resource = "*" }]
  })
}

resource "aws_cloudwatch_log_group" "notify" {
  name              = "/aws/lambda/${local.fn_name}"
  retention_in_days = 14 # cost control: don't keep logs forever
}

resource "aws_lambda_function" "notify" {
  function_name    = local.fn_name
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  architectures    = ["arm64"] # Graviton is about 20% cheaper
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.notify.output_path
  source_code_hash = data.archive_file.notify.output_base64sha256
  timeout          = 10
  memory_size      = 128

  environment {
    variables = {
      NOTIFY_TOKEN = var.notify_token
      SES_SENDER   = var.ses_sender
    }
  }

  depends_on = [aws_cloudwatch_log_group.notify, aws_iam_role_policy_attachment.lambda_logs]
}

resource "aws_apigatewayv2_api" "notify" {
  name          = "${local.fn_name}-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "notify" {
  api_id                 = aws_apigatewayv2_api.notify.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.notify.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "notify" {
  api_id             = aws_apigatewayv2_api.notify.id
  route_key          = "POST /notify"
  target             = "integrations/${aws_apigatewayv2_integration.notify.id}"
  authorization_type = "AWS_IAM"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.notify.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit = 50
    throttling_rate_limit  = 25
  }
}

resource "aws_lambda_permission" "apigw" {
  statement_id  = "AllowAPIGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.notify.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.notify.execution_arn}/*/*"
}

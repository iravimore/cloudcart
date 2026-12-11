
"""CloudCart notification Lambda.

API Gateway (HTTP API) -> Lambda -> CloudWatch Logs / SES.
The order service sends events such as ORDER_CONFIRMED.
"""

import hmac
import json
import logging
import os

logger = logging.getLogger()
logger.setLevel(logging.INFO)

SUBJECTS = {
    "ORDER_CONFIRMED": "Your CloudCart order {order_no} is confirmed",
    "ORDER_PACKED": "Order {order_no} is packed",
    "ORDER_SHIPPED": "Order {order_no} is on its way",
    "ORDER_OUT_FOR_DELIVERY": "Order {order_no} is out for delivery today",
    "ORDER_DELIVERED": "Order {order_no} was delivered",
    "ORDER_CANCELLED": "Order {order_no} has been cancelled",
}


def _reply(code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def _rupees(amount):
    return f"₹{amount:,.0f}"


def lambda_handler(event, context):
    # 1. Mandatory token validation
    headers = {
        k.lower(): v
        for k, v in (event.get("headers") or {}).items()
    }

    expected = os.environ.get("NOTIFY_TOKEN", "")
    supplied = headers.get("x-notify-token", "")

    if not expected or not hmac.compare_digest(supplied, expected):
        return _reply(401, {"error": "unauthorized"})

    # 2. Validate JSON body
    try:
        data = json.loads(event.get("body") or "{}")
    except (json.JSONDecodeError, TypeError):
        return _reply(400, {"error": "body must be valid JSON"})

    if not isinstance(data, dict):
        return _reply(400, {"error": "JSON body must be an object"})

    # 3. Validate event type
    kind = data.get("type", "")

    if not isinstance(kind, str) or kind not in SUBJECTS:
        return _reply(400, {"error": "invalid notification type"})

    # 4. Validate order total
    try:
        total = float(data.get("total", 0))

        if not 0 <= total <= 10_000_000:
            raise ValueError()

    except (TypeError, ValueError, OverflowError):
        return _reply(400, {"error": "invalid order total"})

    # 5. Validate and prepare notification fields
    order_no = str(data.get("order_no", ""))
    name = str(data.get("name", "there"))
    email = data.get("email")
    payment_method = str(data.get("payment_method", ""))

    if email is not None and not isinstance(email, str):
        return _reply(400, {"error": "invalid email"})

    subject = SUBJECTS[kind].format(order_no=order_no)

    message = (
        f"Namaste {name},\n\n"
        f"{subject}.\n"
        f"Order total: {_rupees(total)} ({payment_method}).\n\n"
        "Thank you for shopping with CloudCart."
    )

    # 6. Log notification event (avoid logging customer email)
    logger.info(json.dumps({
        "event": kind,
        "order": order_no,
        "subject": subject,
    }))

    # 7. Send email through AWS SES when configured
    sender = os.environ.get("SES_SENDER")

    if sender and email:
        try:
            import boto3

            boto3.client("ses").send_email(
                Source=sender,
                Destination={"ToAddresses": [email]},
                Message={
                    "Subject": {"Data": subject},
                    "Body": {"Text": {"Data": message}},
                },
            )

        except Exception:
            logger.exception("SES send failed")

    return _reply(200, {
        "sent": True,
        "subject": subject,
    })


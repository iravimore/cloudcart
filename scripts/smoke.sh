#!/usr/bin/env bash
# End-to-end check against a running stack (docker compose up, or a port-forwarded cluster).
set -euo pipefail
BASE="${BASE:-http://localhost:8080}"
J='Content-Type: application/json'

echo "Waiting for services..."
for svc in users products cart orders inventory payments; do
  for i in $(seq 1 60); do
    curl -fs "$BASE/api/$svc/health" >/dev/null && break
    [ "$i" = 60 ] && { echo "FAIL: $svc never became healthy"; exit 1; }
    sleep 3
  done
  echo "  $svc healthy"
done

EMAIL="smoke$RANDOM$RANDOM@example.com"
TOKEN=$(curl -fsS -X POST "$BASE/api/users/register" -H "$J" \
  -d "{\"name\":\"Smoke Tester\",\"email\":\"$EMAIL\",\"password\":\"Passw0rd!x\"}" | jq -r .token)
AUTH="Authorization: Bearer $TOKEN"

COUNT=$(curl -fsS "$BASE/api/products/products" | jq length)
[ "$COUNT" -ge 20 ] || { echo "FAIL: expected 20+ products, got $COUNT"; exit 1; }
echo "catalog ok ($COUNT products)"

ADDR='{"name":"Smoke Tester","phone":"9876543210","line1":"12 MG Road","city":"Pune","state":"Maharashtra","pincode":"411001"}'
before=$(curl -fsS "$BASE/api/inventory/stock/6" | jq .qty)

curl -fsS -X POST "$BASE/api/cart/cart/items" -H "$J" -H "$AUTH" -d '{"product_id":6,"qty":2}' >/dev/null
TOTAL=$(curl -fsS -X POST "$BASE/api/cart/cart/coupon" -H "$J" -H "$AUTH" -d '{"code":"CLOUD12"}' | jq .total)
[ "$TOTAL" = "134998" ] || { echo "FAIL: 2 x 69999 minus the 5000 coupon cap should be 134998, got $TOTAL"; exit 1; }
echo "cart + coupon ok (total Rs $TOTAL)"

KEY="smoke-$RANDOM-$RANDOM-key"
O1=$(curl -fsS -X POST "$BASE/api/orders/orders" -H "$J" -H "$AUTH" -H "Idempotency-Key: $KEY" \
  -d "{\"address\":$ADDR,\"method\":\"COD\"}" | jq -r .order_no)
O2=$(curl -fsS -X POST "$BASE/api/orders/orders" -H "$J" -H "$AUTH" -H "Idempotency-Key: $KEY" \
  -d "{\"address\":$ADDR,\"method\":\"COD\"}" | jq -r .order_no)
[ "$O1" = "$O2" ] || { echo "FAIL: idempotency broken ($O1 vs $O2)"; exit 1; }
echo "order $O1 placed, duplicate request returned the same order"

after=$(curl -fsS "$BASE/api/inventory/stock/6" | jq .qty)
[ "$((before - 2))" = "$after" ] || { echo "FAIL: stock should drop by exactly 2 ($before -> $after)"; exit 1; }
echo "inventory ok ($before -> $after)"

curl -fsS -X POST "$BASE/api/cart/cart/items" -H "$J" -H "$AUTH" -d '{"product_id":6,"qty":1}' >/dev/null
CODE=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$BASE/api/orders/orders" -H "$J" -H "$AUTH" \
  -H "Idempotency-Key: fail-$RANDOM-$RANDOM-key" -d "{\"address\":$ADDR,\"method\":\"UPI\",\"upi_id\":\"fail@upi\"}")
[ "$CODE" = "402" ] || { echo "FAIL: declined UPI should return 402, got $CODE"; exit 1; }
again=$(curl -fsS "$BASE/api/inventory/stock/6" | jq .qty)
[ "$after" = "$again" ] || { echo "FAIL: stock leaked after failed payment ($after -> $again)"; exit 1; }
echo "payment failure ok, stock released"

curl -fsS -X POST "$BASE/api/orders/orders/$O1/cancel" -H "$AUTH" >/dev/null
final=$(curl -fsS "$BASE/api/inventory/stock/6" | jq .qty)
[ "$final" = "$before" ] || { echo "FAIL: cancel should restore stock ($before vs $final)"; exit 1; }
echo "cancel + restock ok"
echo "ALL GOOD"

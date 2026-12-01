#!/bin/sh
# Runs the curl examples of EXTERNAL_API.md against the isolated test environment (through nginx)
# and checks status codes and key fields. Start the environment first: sh e2e/api-test-env.sh up
set -eu
cd "$(dirname "$0")/.."
B=http://localhost:8082/api/v1
. ./e2e/.apitest-ids.env
PASS=0 FAIL=0
json() { python3 -c "import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {}, {'d': d}))" "$1"; }

check() {  # check <label> <expected status> <actual status> [<expected value> <actual value>]
  if [ "$2" = "$3" ] && { [ $# -lt 5 ] || [ "$4" = "$5" ]; }; then
    PASS=$((PASS + 1)); echo "PASS  $1"
  else
    FAIL=$((FAIL + 1)); echo "FAIL  $1 (status $3, expected $2${5:+, value '$5' expected '$4'})"
  fi
}
req() {  # req <method> <path> [json body] [idempotency key] -> sets CODE and BODY
  if [ -n "${3:-}" ]; then
    OUT=$(curl -s -w '\n%{http_code}' -X "$1" "$B$2" -H 'Content-Type: application/json' ${4:+-H "Idempotency-Key: $4"} -d "$3")
  else
    OUT=$(curl -s -w '\n%{http_code}' -X "$1" "$B$2" -H 'Content-Type: application/json')
  fi
  CODE=$(printf '%s' "$OUT" | tail -n 1)
  BODY=$(printf '%s' "$OUT" | sed '$d')
}
as() { sh e2e/api-test-env.sh as "$1" > /dev/null; }

echo "== metadata"
req GET /openapi.json; check "GET /openapi.json" 200 "$CODE" 18 "$(printf "%s" "$BODY" | json 'sum(len(v) for v in d["paths"].values())')"
req GET /docs; check "GET /docs (Swagger UI)" 200 "$CODE"
req GET /ai-instructions.md; check "GET /ai-instructions.md" 200 "$CODE"

echo "== as alice (admin + banker)"
as alice
req GET /me; check "GET /me" 200 "$CODE" banker "$(printf "%s" "$BODY" | json 'd["bank_role"]')"
req GET /family; check "GET /family" 200 "$CODE" "API 測試家" "$(printf "%s" "$BODY" | json 'd["name"]')"
req GET /family/members; check "GET /family/members" 200 "$CODE" 3 "$(printf "%s" "$BODY" | json 'len(d)')"
req GET /categories; check "GET /categories" 200 "$CODE" 16 "$(printf "%s" "$BODY" | json 'len(d)')"
req POST /notes '{"title":"買牛奶","content":"兩瓶"}'
check "POST /notes (private by default)" 201 "$CODE" False "$(printf "%s" "$BODY" | json 'd["shared"]')"
PRIVATE_ID=$(printf "%s" "$BODY" | json 'd["id"]')
req POST /notes '{"title":"倒垃圾","shared":true,"category":"family","event_date":"2030-01-07","recurrence":"weekly"}'
check "POST /notes (shared, dated, weekly)" 201 "$CODE" weekly "$(printf "%s" "$BODY" | json 'd["period_type"]')"
SHARED_ID=$(printf "%s" "$BODY" | json 'd["id"]')
req GET "/notes?q=%E5%9E%83%E5%9C%BE&limit=100"; check "GET /notes?q=垃圾 finds the new note" 200 "$CODE" True "$(printf "%s" "$BODY" | json "any(n['id'] == '$SHARED_ID' for n in d['items'])")"
req GET "/notes/$SHARED_ID"; check "GET /notes/{id}" 200 "$CODE"
req GET /bank/accounts; check "GET /bank/accounts" 200 "$CODE" 1 "$(printf "%s" "$BODY" | json 'len(d["items"])')"
req GET "/bank/accounts/$BOB_ACCOUNT_ID"; check "GET /bank/accounts/{id}" 200 "$CODE"
START=$(printf "%s" "$BODY" | json 'd["balance"]')

echo "== as bob (depositor): deposit request"
as bob
req GET "/notes/$PRIVATE_ID"; check "bob cannot read alice's private note" 404 "$CODE"
K="curl-dep-$(date +%s)"
req POST /bank/deposits '{"amount":"500.00","memo":"壓歲錢"}' "$K"
check "POST /bank/deposits" 201 "$CODE" pending_banker_confirmation "$(printf "%s" "$BODY" | json 'd["status"]')"
DEP=$(printf "%s" "$BODY" | json 'd["id"]')
req POST /bank/deposits '{"amount":"500.00","memo":"壓歲錢"}' "$K"
check "retry with same Idempotency-Key returns the same request" 200 "$CODE" "$DEP" "$(printf "%s" "$BODY" | json 'd["id"]')"
req POST "/bank/requests/$DEP/confirm"; check "depositor cannot confirm" 403 "$CODE"

echo "== as alice: confirm deposit"
as alice
req GET "/bank/requests?status=open"; check "GET /bank/requests?status=open" 200 "$CODE"
req POST "/bank/requests/$DEP/confirm"; check "POST /bank/requests/{id}/confirm (deposit)" 200 "$CODE" completed "$(printf "%s" "$BODY" | json 'd["status"]')"
LEDGER=$(printf "%s" "$BODY" | json 'd["ledger_transaction_id"]')
req POST "/bank/requests/$DEP/confirm"; check "duplicate confirmation posts nothing new" 200 "$CODE" "$LEDGER" "$(printf "%s" "$BODY" | json 'd["ledger_transaction_id"]')"

echo "== withdrawal: bob requests, alice delivers, bob acknowledges"
as bob
req POST /bank/withdrawals '{"amount":"200.00"}' "curl-wd-$(date +%s)"
check "POST /bank/withdrawals" 201 "$CODE"
WD=$(printf "%s" "$BODY" | json 'd["id"]')
req GET "/bank/accounts/$BOB_ACCOUNT_ID"; check "amount reserved" 200 "$CODE" 200.00 "$(printf "%s" "$BODY" | json 'd["reserved_amount"]')"
req POST "/bank/requests/$WD/acknowledge"; check "acknowledge before delivery is refused" 409 "$CODE"
as alice
req POST "/bank/requests/$WD/confirm"; check "banker confirms delivery" 200 "$CODE" pending_depositor_confirmation "$(printf "%s" "$BODY" | json 'd["status"]')"
as bob
req POST "/bank/requests/$WD/acknowledge"; check "POST /bank/requests/{id}/acknowledge" 200 "$CODE" completed "$(printf "%s" "$BODY" | json 'd["status"]')"
req GET "/bank/accounts/$BOB_ACCOUNT_ID"
EXPECT=$(python3 -c "from decimal import Decimal; print(Decimal('$START') + Decimal('300.00'))")
check "balance = start + 500 - 200" 200 "$CODE" "$EXPECT" "$(printf "%s" "$BODY" | json 'd["balance"]')"
req GET "/bank/accounts/$BOB_ACCOUNT_ID/transactions?limit=5"; check "GET /bank/accounts/{id}/transactions" 200 "$CODE"
req GET /notifications; check "GET /notifications" 200 "$CODE"
req GET /notifications/unread-count; check "GET /notifications/unread-count" 200 "$CODE"

echo "== isolation and forbidden operations"
as eve
req GET "/bank/accounts/$BOB_ACCOUNT_ID"; check "other family cannot see bob's account" 404 "$CODE"
req GET "/notes/$SHARED_ID"; check "other family cannot see the shared note" 404 "$CODE"
as carol
req GET /bank/accounts; check "member without account sees no accounts" 200 "$CODE" 0 "$(printf "%s" "$BODY" | json 'len(d["items"])')"
CODE=$(curl -s -o /dev/null -w '%{http_code}' -X DELETE "$B/notes/$SHARED_ID"); check "DELETE /notes/{id} does not exist" 405 "$CODE"
CODE=$(curl -s -o /dev/null -w '%{http_code}' -X PATCH "$B/notes/$SHARED_ID" -H 'Content-Type: application/json' -d '{"title":"x"}'); check "PATCH /notes/{id} does not exist" 405 "$CODE"

echo "== hardening of the unauthenticated test API"
CODE=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$B/notes" -d 'title=x'); check "POST without JSON content type is refused" 415 "$CODE"
CODE=$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: attacker.example' "$B/me"); check "foreign Host header is refused (DNS rebinding)" 400 "$CODE"

as alice
echo "== $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]

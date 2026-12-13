#!/usr/bin/env bash
# 驗收步驟：對執行中的 API（預設 http://127.0.0.1:8000）跑一次正常流程與異常流程。
# 用法：先在另一個終端機執行 `uvicorn app.main:app`，再執行 `bash scripts/demo.sh`
set -euo pipefail
cd "$(dirname "$0")/.."
API=${API:-http://127.0.0.1:8000}
j() { python3 -c "import sys,json;d=json.load(sys.stdin);print(json.dumps(eval(sys.argv[1]),ensure_ascii=False,indent=1))" "$1"; }
step() { printf '\n\033[1m== %s ==\033[0m\n' "$1"; }

step "0. 健康檢查（模型版本、資料到幾月）"
curl -s "$API/health" | j 'd'

step "1. 建立使用者，取得 token（只顯示一次）"
EMAIL="demo-$(date +%s)@example.com"
TOKEN=$(curl -s -X POST "$API/users" -H 'Content-Type: application/json' -d "{\"email\":\"$EMAIL\"}" | j 'd["token"]' | tr -d '"')
AUTH="Authorization: Bearer $TOKEN"
echo "token 已取得（${TOKEN:0:8}…）"

step "2. 匯入房源表 sample/listings_demo.csv（新增／重複／拒收與原因）"
curl -s -X POST "$API/listings/import" -H "$AUTH" -H 'Content-Type: text/csv' --data-binary @sample/listings_demo.csv | j 'd'

step "3. 正常：對第 1 筆算出價建議（家庭月收入 18 萬，只用來算負擔率、不儲存）"
curl -s -X POST "$API/listings/1/evaluations" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"condition":"move_in","finance":{"monthly_income":180000}}' -w '\nHTTP %{http_code}\n' | tee /tmp/tlm_eval.txt | head -n -1 | j '{k:d["result"][k] for k in ("offer","market_band","market","comparables","loan")}'
tail -1 /tmp/tlm_eval.txt

step "4. 重複送出同一個請求：回 200 與同一筆評估，不重複建立"
curl -s -o /dev/null -w 'HTTP %{http_code}\n' -X POST "$API/listings/1/evaluations" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"condition":"move_in","finance":{"monthly_income":180000}}'
curl -s "$API/listings/1/evaluations" -H "$AUTH" | j '{"評估筆數": len(d)}'

step "5. 異常：附近可比成交不足（山區那筆）→ 422，不給出價"
curl -s -X POST "$API/listings/6/evaluations" -H "$AUTH" -H 'Content-Type: application/json' -d '{}' -w '\nHTTP %{http_code}\n'

step "6. 異常：格式錯誤（坪數負數、多送 admin 欄位）→ 422，資料不寫入"
curl -s -X POST "$API/listings" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"address":"虛構路1號","lat":25.05,"lon":121.55,"type":"華廈","ping":-3,"age":20,"floor":3,"total_floors":7,"admin":true}' -w '\nHTTP %{http_code}\n'

step "7. 異常：越權存取，另一個使用者讀第 1 筆 → 404（和不存在一樣）"
OTHER=$(curl -s -X POST "$API/users" -H 'Content-Type: application/json' -d "{\"email\":\"other-$EMAIL\"}" | j 'd["token"]' | tr -d '"')
curl -s "$API/listings/1" -H "Authorization: Bearer $OTHER" -w '\nHTTP %{http_code}\n'

step "8. 異常：沒帶 token → 401"
curl -s "$API/listings" -w '\nHTTP %{http_code}\n'

# 臺北中古屋出價建議 API

taipei-life-map 的後端。使用者**匯入自己整理的房源表**，API 用內政部實價登錄算出**保守／合理／積極三段出價**、附近行情帶、市場燈號與房貸月付，評估紀錄只有本人看得到。

- 線上 app（前端，既有作品）：https://rubychen8407.github.io/taipei-life-map/
- 技術：Python 3.12、FastAPI、SQLAlchemy 2（ORM）、SQLite、pytest

## 這次新增了什麼（和既有作品的分界）

| | 來源 |
|---|---|
| 估價模型（迴歸＋可比案例殘差分位數）、實價登錄資料管線、回測、`config/finance.json` | **既有**：`scripts/build_realprice.py`、`data/*.json`（GitHub Actions 每月 2、12、22 日重建） |
| 地圖、生活機能、房源匯入的前端 | **既有**：`index.html` |
| **這個 `api/` 資料夾**：REST API、資料模型、使用者與權限、匯入驗證、去重、冪等評估、錯誤處理、測試 | **本次新增** |

API **直接 import** `scripts/build_realprice.py` 的模型函式（`base_x`、`similarity`、`wquantile`、`dist_m`），不複製公式；`tests/test_consistency.py` 從 `index.html` 抽出原本的 JavaScript，用 Node 跑同一批 80 個隨機物件，逐項比對 API 的結果到 1e-6。

## 啟動

```bash
cd api
python3 -m pip install -r requirements.txt
uvicorn app.main:app --reload        # http://127.0.0.1:8000/docs（Swagger）
```

需要 repo 根目錄的 `data/realprice.json`、`data/valuation.json`、`data/city.json`、`config/finance.json`、`taipei_districts.geojson`（都已在 repo 裡）。資料庫預設是 `api/tlm_api.db`（SQLite，第一次啟動自動建表）；可用環境變數 `TLM_DATABASE_URL` 換成其他資料庫。

## 驗收步驟

```bash
uvicorn app.main:app &          # 先啟動
bash scripts/demo.sh            # 跑一次正常＋異常流程，每步印出回應與 HTTP 狀態碼
```

| # | 操作 | 預期結果 |
|---|---|---|
| 1 | `POST /users` | 201，回傳 token（只出現這一次） |
| 2 | `POST /listings/import` 上傳 `sample/listings_demo.csv`（10 列） | 200：新增 6、重複 1、拒收 3（缺座標／不在臺北市／樓層不合理），另回報 1 筆危險連結已略過 |
| 3 | `POST /listings/1/evaluations` | 201：保守 ≤ 合理 ≤ 積極 ≤ 開價，附可比案例數、行情帶、市場燈號、月付、負擔率 |
| 4 | 同一個請求再送一次 | **200**，同一筆評估 id，不重複建立 |
| 5 | 對山區那筆（可比成交 0 筆）評估 | **422** `insufficient_comparables`，不給出價、不寫入 |
| 6 | `POST /listings` 坪數 −3、多送 `admin` 欄位 | **422** `validation_error`，列出欄位，不回顯輸入值 |
| 7 | 另一個使用者讀 `/listings/1` | **404**（和不存在一樣，不透露資料存在） |
| 8 | 沒帶 token | **401** |

`sample/listings_demo.csv` 全部是**虛構地址與 example.com 連結**；座標落在臺北市各區，用來產生真實的估價結果。

## API

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/health` | 模型版本、資料月份、成交筆數 |
| POST | `/users` | 建立使用者、取得 token |
| POST | `/listings` | 新增一筆房源（JSON）；重複 → 409 |
| POST | `/listings/import` | 匯入 CSV／TSV（`Content-Type: text/csv`，≤ 1 MB、≤ 500 列） |
| GET | `/listings`、`/listings/{id}` | 我的房源 |
| POST | `/listings/{id}/evaluations` | 出價評估；同輸入再送 → 200 回原本那筆 |
| GET | `/listings/{id}/evaluations`、`/evaluations/{id}` | 評估紀錄 |

錯誤一律是 `{"error": {"code", "message", "details"?}}`：401 `unauthorized`、404 `listing_not_found`／`evaluation_not_found`、409 `duplicate_listing`／`email_taken`、413 `file_too_large`／`too_many_rows`、422 `validation_error`／`invalid_listing`／`insufficient_comparables`／`no_address_column`／`bad_encoding`、500 `internal_error`（只回追蹤編號）。

### 匯入格式

和 app 的「匯入房源」相同：第一個含「地址」的列是欄位名稱，欄位名稱用比對的（`地址`、`緯度`、`經度`、`型態`、`開價(萬)`、`坪數`、`樓層`、`屋齡`、`連結`）。
比 app 嚴格：app 會猜缺的型態與樓層（預設 4/7），API 為了不存進錯誤資料，缺或不合理就拒收該列並說明原因。重複判斷同 app：有連結用連結，沒有用「地址｜開價｜樓層」。

## 資料模型

```
users 1 ─── N listings 1 ─── N evaluations
users:       id, email(unique), token_hash(unique, SHA-256), created_at
listings:    id, owner_id→users, dedupe_key, address, lat, lon, district, type, ping, age,
             floor, total_floors, ask_price, link, created_at        UNIQUE(owner_id, dedupe_key)
evaluations: id, owner_id→users, listing_id→listings, input_hash, model_version,
             inputs(JSON), result(JSON), created_at                  UNIQUE(listing_id, input_hash, model_version)
```

- 評估存**快照**：模型每月重建，舊評估仍看得到當時的輸入、結果與模型版本（`valuation.json` 的 `built`）。
- 冪等：同一房源、同一組輸入、同一版模型只存一筆；同時送兩次由唯一鍵擋下。
- **家庭月收入不寫入資料庫**：只用來當下計算負擔率（`burden_ratio`），之後查詢就不顯示。

## 業務規則

1. 可比案例：同型態、近 24 個月、1.2 公里內、屋齡 ±12 年、坪數 0.5～2 倍，依距離／屋齡／坪數／樓層相似度取最像的 25 筆；**少於 10 筆不給出價**。
2. 合理價＝可比案例殘差的距離加權第 (0.5 + 0.15·H) 分位，H 是市場燈號（−1 買方～+1 賣方）；保守／積極各 ∓0.4 分位。
3. 生活機能位置加減分，上下限 ±8%。
4. 局部／全室翻修分別扣掉裝潢預算的 30%／60%。
5. 三段出價都不超過開價。
6. 房貸：預設 8 成、30 年、五大銀行新承做利率（`config/finance.json`，每個數字附來源），本息平均攤還；另算利率 +1 個百分點的壓力測試。

模型準確度（`data/valuation.json` 回測，訓練資料只用 2026-07 之前、測 2026-07 之後的 1,555 筆實際成交）：中位數誤差 7.4%、80% 的案件誤差在 15% 以內、實際成交價落在 10～90 分位區間的比例 77%。

## 測試

```bash
cd api && python3 -m pytest -q        # 27 項，約 3 秒
```

| 檔案 | 內容 |
|---|---|
| `test_flow.py` | 正常流程、三段出價順序與開價上限、翻修扣減、冪等、收入不儲存 |
| `test_failures.py` | 格式錯誤、業務驗證、重複（409）、可比不足、檔案過大／列數過多／編碼錯誤 |
| `test_security.py` | 未登入、越權（4 種路徑）、SQL Injection、危險連結、500 不外洩、token 只存雜湊、安全標頭 |
| `test_consistency.py` | 與 `index.html` 原本的 JavaScript 逐項比對（需要 Node.js） |

GitHub Actions（`.github/workflows/tests.yml` 的 `api` job）每次 push／PR 都會跑。

## 已知限制與下一步

- 地址轉座標不在範圍內：沒有緯度／經度的列回報「找不到位置」。下一步可接臺北市門牌位置資料（`build_realprice.py` 已有 `AddrIndex`）。
- 行政區用多邊形判斷，app 用 grid cell，邊界附近極少數點可能分到不同區。
- 只支援一般房貸試算；app 的青安 3.0 分段利率還沒搬過來。
- token 沒有過期與撤銷機制、沒有速率限制；正式上線應改用 Supabase Auth（app 已在用）的 JWT 並加速率限制。
- SQLite 適合 MVP；多人同時寫入時換 PostgreSQL（只需改 `TLM_DATABASE_URL`）。

# 資料檢索與證據建構

台北市觀光 AI Agent Harness 採 **多階段資料庫檢索（Multi-stage Retrieval）** 與 **Evidence Builder**，確保 LLM 僅基於資料庫證據產生回答，不編造資料。

本文件反映實際程式碼（`src/data/`），不描述尚未實作的功能。

## 1. 設計原則

- 不依賴向量資料庫，直接在 SQLite 上執行檢索。
- 所有階段都是決定性的（規則 + SQLite FTS5），不由 LLM 即時決定檢索策略。
- 使用者指定的硬約束（行政區）絕不放寬，結果絕不外洩到其他行政區。
- UNKNOWN 屬性值不視為匹配，不會被當作事實呈現。

## 2. Multi-stage Retrieval 四個階段

實作於 `src/data/retrieval.py` `MultiStageRetriever`。

| 階段 | 名稱 | 作法 | 硬約束 |
|------|------|------|--------|
| Stage 1 | Exact Search | SQL 精確匹配行政區 + 分類 | 行政區不放寬 |
| Stage 2 | Semantic Mapping | 語意對應表將自然語言對應官方分類 | 行政區不放寬 |
| Stage 3 | Controlled Relaxation | 保留行政區，放寬分類條件 | 行政區不放寬 |
| Stage 4 | SQLite FTS5 | 全文搜尋景點名稱／介紹／標籤，bm25 排名 | 行政區不放寬 |
| — | Ranking & Dedup | 相關性排序 + 去重 | — |

語意對應表為 `src/data/semantic_mapping.py`，由人工維護，**不由 LLM 即時決定**。

### Stage 0: Query Understanding

規則式將自然語言查詢解析為 `AttractionQuery`（`src/data/retrieval.py` `parse_query`），提取：
- `district`（行政區，硬約束，支援多區）
- `category` / `categories`（分類）
- `exclude_category`（排除分類，例如「除了溫泉之外」）
- `keywords`（關鍵字，用於 FTS5 全文檢索）

## 3. 語意對應表

`src/data/semantic_mapping.py` `SEMANTIC_MAPPING` 將使用者用語映射到官方分類與關鍵字，例如：

| 使用者用語 | 對應官方分類範例 | 關鍵字範例 |
|------------|-----------------|-----------|
| 戶外踏青 | 生態類、遊憩類、自然風景類、都會公園類 | 散步、健行、賞景 |
| 雨天 / 室內 / 避雨 | 藝文場館類、生態場館類、商圈商店類、宗教廟宇類、文化類 | 室內、博物館、美術館 |
| 古蹟 | 文化資產類、文化類、宗教廟宇類 | 古蹟、文化資產 |
| 親子 | 都會公園類、公園綠地類、生態場館類、觀光遊樂業類 | 親子、兒童、家庭 |
| 溫泉 | 溫泉類 | 泡湯、溫泉 |
| 健行 / 步道 | 森林遊樂區類、體育健身類、自然風景類 | 步道、登山、爬山 |
| 文創 / 展覽 | 藝文場館類、文化類 | 文創、展覽、藝文 |

每個條目包含 `categories`（官方分類清單）、`keywords`（自由文字關鍵字）。新對應由人工在此檔案新增，可審計。

## 4. Evidence Builder（證據建構器）

實作於 `src/data/evidence_builder.py`。

將原始工具結果轉為欄位級證據，每個欄位標註狀態：

| 狀態 | 說明 |
|------|------|
| `confirmed` | 資料庫有此欄位且有值（非空、非 "unknown"） |
| `unknown` | 欄位缺失、null、或明確為 "unknown" |

資料集確實提供的欄位（name, district, category, categories, tags, description, address, phones, source_url）：存在即 confirmed。

資料集**不提供**的屬性（indoor_outdoor, family_friendly, rainy_day_suitable, suitable_for, activity_types, features）不列為可驗證事實，LLM 不得對其臆測；若使用者詢問這些屬性，代理人應誠實說明「資料未提供」。

### 舉例

| 欄位 | 狀態 | 說明 |
|------|------|------|
| 景點名稱 | confirmed | 資料庫有此欄位且有值 |
| 所在行政區 | confirmed | 資料庫有此欄位且有值 |
| 官方分類 | confirmed | 資料庫有此欄位且有值 |
| 景點介紹 | confirmed | 資料庫有原始資料 |
| 電話 | confirmed | 資料庫有此欄位且有值 |
| 室內/戶外 | 不適用 | 資料庫未提供，LLM 不得宣稱 |
| 親子適合度 | 不適用 | 資料庫未提供，LLM 不得宣稱 |
| 雨天適合度 | 不適用 | 資料庫未提供，LLM 不得宣稱 |

對應程式碼：`src/data/evidence_builder.py` `build_attraction_evidence()`、`summarize_attraction()`。

## 5. Claim Validator（事實主張驗證）

實作於 `src/data/claim_validator.py`。

逐項檢查回答中的事實主張，分類為：

| 判定 | 說明 |
|------|------|
| `supported` | 證據確認所宣稱的值 |
| `contradicted` | 證據直接與宣稱矛盾 |
| `unknown` | 無確認證據（資料不足） |

`UNKNOWN` 不視為通過：景點可能存在（entity grounding），但特定屬性宣告（如「適合親子」、「室內」）因資料庫未提供而為 unknown。

對應程式碼：`src/data/claim_validator.py` `validate_claims()`、`summary()`。

## 6. Groundedness Checker（細緻根據性）

實作於 `src/data/groundedness_checker.py` `GroundednessChecker`，評估 4 項細緻 groundedness：

| 準則 | 說明 |
|------|------|
| `entity_grounding` | 景點是否存在資料庫 |
| `district_grounding` | 行政區是否正確 |
| `category_grounding` | 分類是否有來源支持 |
| `recommendation_grounding` | 推薦理由是否超出資料 |

已移除 `description_grounding`、`attribute_grounding`、`unsupported_claims` 三項，因資料集不存在對應欄位，這三項在舊版中會永遠回傳 `UNKNOWN` 並干擾評估結果。新版不再將資料集未提供的屬性列入 Groundedness Checker 的評估準則，不計算這些項目的分數，也不將不存在的證據解讀為 PASS。若使用者詢問資料集未提供的屬性，代理人仍應回覆「資料不足」。

每項結果為 `PASS / UNKNOWN / FAIL`：
- `PASS`：主張由資料庫證據確認。
- `UNKNOWN`：資料庫未提供，無法驗證（誠實差距）。
- `FAIL`：主張與資料庫矛盾或編造。

`UNKNOWN` 與 `FAIL` 分開：UNKNOWN 代表「資料庫沒說」，FAIL 代表「回答說了資料庫不支持的東西」。

對應程式碼：`src/data/groundedness_checker.py` `GroundednessChecker.check()`。

## 7. 資料來源

- 景點資料：交通部觀光署開放資料，共 **377 筆**（以 `data/processed/attractions.json` 實際資料為準），涵蓋台北市 12 個行政區。
- 資料品質檢查：`scripts/build_taipei_attractions.py` 執行 Pydantic 資料品質檢查（不需 LLM），檢查名稱重複、行政區有效性、地址缺漏、經緯度範圍、分類標準、介紹空缺、來源保留。
- 分類標準：交通部觀光署「觀光資料標準 V2.1」，分類依據「景點類型代碼 (AttractionClassEnum)」共 23 類。

觀光資料來源：https://data.gov.tw/dataset/7777

## 8. 對應程式碼

| 功能 | 檔案 |
|------|------|
| Multi-stage Retrieval | `src/data/retrieval.py` |
| 語意對應表 | `src/data/semantic_mapping.py` |
| Evidence Builder | `src/data/evidence_builder.py` |
| Claim Validator | `src/data/claim_validator.py` |
| Groundedness Checker | `src/data/groundedness_checker.py` |
| 資料品質檢查 | `scripts/build_taipei_attractions.py` |
| 景點資料集 | `data/processed/attractions.json` |

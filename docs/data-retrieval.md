# 資料檢索與證據驗證

本系統透過資料檢索與多層驗證機制，確保 LLM（大型語言模型）只根據實際資料回答，避免產生錯誤或虛構資訊。

## 一、資料來源

項目 | 說明
--- | ---
景點資料 | 交通部觀光署開放資料，共 377 筆，涵蓋台北市 12 個行政區
天氣資料 | Open-Meteo API，提供即時天氣及未來 7 天預報
資料網址 | https://data.gov.tw/dataset/7777

景點資料包含以下欄位：

`name`、`district`、`category`、`categories`、`tags`、`description`、`address`、`phones`、`source_url`。

資料中沒有提供的資訊，例如室內或戶外、是否適合親子、是否適合雨天遊玩等，系統不會自行推測，而是明確告知使用者「資料未提供」。

## 二、多階段資料檢索（Multi-stage Retrieval）

實作於 `src/data/retrieval.py`，共分為四個階段，逐步提高搜尋彈性，但始終保留使用者指定的行政區，不會擴大搜尋範圍。

階段 | 名稱 | 搜尋方式
--- | --- | ---
1 | Exact Search | 精確比對行政區與景點分類
2 | Semantic Mapping | 將使用者的自然語言轉換成官方分類
3 | Controlled Relaxation | 保留行政區，放寬分類條件
4 | SQLite FTS5 | 搜尋景點名稱、介紹及標籤

語意對應表位於 `src/data/semantic_mapping.py`，由人工維護，避免 LLM 自行判斷分類而產生錯誤。

## 三、證據建構（Evidence Builder）

系統會將搜尋結果整理成欄位級證據，並標記每項資料的狀態。

狀態 | 說明
--- | ---
confirmed | 資料庫有此欄位，且有實際內容
unknown | 欄位不存在、沒有資料或內容為 unknown

如果資料庫沒有提供某項資訊，就不會將它當成已確認的事實，避免 LLM 自行補充或猜測。

## 四、事實驗證（Claim Validator）

系統會逐一檢查回答中的事實，確認是否有資料支持。

判定 | 說明
--- | ---
supported | 有資料可以證明
contradicted | 回答內容與資料不符
unknown | 缺乏資料，無法確認

透過這個機制，可以降低 LLM 提供錯誤資訊的風險。

## 五、回答可信度檢查（Groundedness Checker）

系統會從四個面向檢查回答是否有資料依據：

1. entity_grounding：推薦的景點是否真實存在。
2. district_grounding：景點所屬行政區是否正確。
3. category_grounding：景點分類是否有資料支持。
4. recommendation_grounding：推薦理由是否超出資料能證明的範圍。

每項檢查分為三種結果：

結果 | 說明
--- | ---
PASS | 有資料支持，檢查通過
UNKNOWN | 缺乏資料，無法確認
FAIL | 與資料矛盾或出現無根據的內容

## 六、對應程式檔案

功能 | 程式檔案
--- | ---
多階段資料檢索 | `src/data/retrieval.py`
語意分類對應 | `src/data/semantic_mapping.py`
證據建構 | `src/data/evidence_builder.py`
事實驗證 | `src/data/claim_validator.py`
回答可信度檢查 | `src/data/groundedness_checker.py`

整體流程簡單來說：

1. 搜尋資料：從景點資料庫找出符合條件的景點。
2. 整理證據：確認每項資料是否有實際內容。
3. 驗證事實：檢查 LLM 的回答是否符合資料。
4. 檢查可信度：確認景點、行政區、分類及推薦理由是否有依據。

核心目的：讓 LLM 有資料才回答，沒有資料就明確告知，避免產生不實資訊。

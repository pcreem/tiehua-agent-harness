# 觀光知識分類與標籤架構

本文件定義「啾啾 / 阿特 / 鏡頭君 / 高雄熊」等台灣 AI 旅遊中樞的觀光知識結構化分類體系與標籤規範，供 RAG 向量檢索、Function Calling 意圖路由與知識庫內容管理使用。

## 一、頂層分類體系 (Top-level Category)

| 分類代碼 | 中文名稱 | 英文名稱 | 日文名稱 | 說明 |
|----------|----------|----------|----------|------|
| sightseeing | 觀光景點 | Sightseeing | 観光スポット | 景點、名勝、博物館、寺廟、歷史古蹟 |
| activity | 活動 | Activity | アクティビティ | 體驗活動、節慶、步道、產業參觀 |
| nature | 自然 | Nature | 自然 | 森林遊樂區、自然風景區、生態保護區 |
| accommodation | 住宿 | Accommodation | 宿泊 | 飯店、民宿、露營、溫泉旅館 |
| food | 美食 | Food | 飲食 | 餐廳、小吃、夜市、特色料理 |
| service | 服務 | Service | サービス | 旅遊服務、資訊中心、無障礙設施 |

## 二、次級分類與標籤規範 (Sub-categories & Tags)

### sightseeing
標籤範例：`博物館`, `寺廟`, `歷史古蹟`, `美術館`, `文化景觀`, `夜景`

### activity
標籤範例：`步道`, `森林浴`, `節慶活動`, `產業參觀`, `水上活動`, `騎乘`

### nature
標籤範例：`森林遊樂區`, `國家公園`, `濕地`, `溫泉`, `生態`, `星空`

### accommodation
標籤範例：`飯店`, `民宿`, `露營`, `溫泉旅館`, `青旅`, `度假村`

### food
標籤範例：`餐廳`, `小吃`, `夜市`, `素食`, `地方料理`, `咖啡廳`

### service
標籤範例：`旅遊服務`, `資訊中心`, `無障礙`, `停車場`, `導覽`

## 三、標籤命名規則

1. **小寫英文** 為主 (例：`nature`, `museum`, `trail`)；中文標籤需與分類對應。
2. **禁止重複標籤**：同一筆資料的 `tags` 陣列內不得出現重複項目。
3. **標籤來源**：以官方 `AttractionClasses` 類別代碼對照表為主，必要時補充場景標籤。
4. **最大數量**：單筆資料標籤建議不超過 5 個，避免過度分類稀釋檢索權重。
5. **繁體中文優先**：所有可讀性欄位（名稱、地址、描述）以繁體中文為主，En/Ja 欄位視為可選補充。

## 四、RAG 向量檢索分類欄位規格

每筆向量文件應包含以下結構化欄位，以支援 Metadata 過濾與分類路由：

| 欄位 | 類型 | 必填 | 說明 |
|------|------|------|------|
| id | string | 是 | 景點唯一識別碼 |
| name | object{zh-TW, en?, ja?} | 是 | 多語系名稱 |
| category | enum | 是 | 頂層分類 (sightseeing/activity/nature/accommodation/food/service) |
| tags | string[] | 是 | 標籤陣列，內部不得重複 |
| city | string | 是 | 所在縣市 |
| district | string | 否 | 所在鄉鎮市區 |
| indoor_outdoor | enum{indoor, outdoor, both} | 是 | 室內/室外屬性，供雨天路由使用 |
| family_suitability | enum{high, medium, low, unknown} | 否 | 家庭適宜度 |
| confidence | float | 否 | 資料品質信心分 (0.0~1.0) |
| last_updated | ISO 8601 | 否 | 最後更新時間 |
| source_url | string | 否 | 官方資料來源連結 |

## 五、內容管理流程 (Content Management)

1. **擷取**：定期自動抓取交通部觀光署開放資料 (AttractionList / FeeList / ServiceTimeList)。
2. **合併**：以 `merge_attraction_data.py` 合併為統一 schema v2，去除重複標籤。
3. **審核**：人工審核 `quality.reviewed_by` 與 `review_date`，標註資料品質。
4. **向量化**：透過嵌入模型轉為向量，儲存於向量資料庫 (Chroma / pgvector)。
5. **更新**：資料來源變更時重新擷取，並維護版本與回滾機制。

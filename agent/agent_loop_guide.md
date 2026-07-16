# Excel Search Agent Loop 圖解

這份文件把目前專案的 `LangGraph` agent 流程拆成三部分：

1. 整體 loop 怎麼跑
2. 各 tool 負責什麼
3. `think` / `reflect` / `answer` 各自做什麼

## 1. 整體 Loop

```mermaid
flowchart TD
  U[使用者問題] --> C[compress<br/>壓縮對話歷史]
  C --> Q[clarify<br/>問題是否可搜尋]

  Q -->|不清楚| F[followup<br/>追問使用者]
  Q -->|清楚| T[think<br/>LLM 決定下一步]

  T -->|tool_calls| E[execute<br/>執行工具]
  T -->|直接回答| A[answer<br/>生成回答]

  E --> R[reflect<br/>評估資料是否足夠]
  R -->|sufficient| A
  R -->|need_more_search| T
  R -->|need_user_input| F
  R -->|cannot_answer| F
  R -->|auto_read| AR[auto_read<br/>自動讀候選檔]
  AR --> A

  A --> END[結束]
  F --> END
```

## 2. Tool 分布

| Tool | 職責 | 典型輸入 | 典型輸出 |
|---|---|---|---|
| `search_filename` | 搜檔名 | 檔名關鍵字 | 候選檔案與路徑 |
| `search_content` | 搜內容 | 關鍵字、縮寫 | 命中的檔案與命中數 |
| `read_file` | 讀檔並命中列 | `file_path` + `keywords` | 命中列或全文摘要 |
| `read_excel_full` | 完整解析 Excel | `file_path` + 可選範圍 | Sheet、列、欄位位置完整文字 |
| `list_files` | 列文件清單 | `project` / `folder_hint` | 專案下檔案列表 |

## 3. 各節點在做什麼

### `compress`
- 檢查對話輪數與字數是否超標。
- 只有超標才會把舊對話壓成摘要。
- 不改本輪工具結果，只影響下一輪 `think` 的上下文。

### `clarify`
- 判斷問題是否足夠讓 agent 開始搜尋。
- 原則是「寧可放行搜尋，也不要太早卡住使用者」。
- 如果真的缺資訊，才走 `followup`。

### `think`
- 這是主 LLM 的 ReAct 思考節點。
- 它只負責選工具或直接回答，不負責執行工具。
- 依 prompt 規則決定：
  - 先搜檔名或內容
  - 找到路徑後再讀檔
  - 需要完整檔案就用 `read_excel_full`

### `execute`
- 純程式執行工具。
- 先修正參數別名，再修正 LLM 常犯錯誤。
- 例如把錯誤的 `read_file(file_path="search_filename")` 轉成真正的 `search_filename(...)`。

### `reflect`
- 判斷目前證據是否足以回答。
- 先做規則檢查，再由 LLM 輔助判斷。
- 主要輸出是：
  - `sufficient`
  - `need_more_search`
  - `need_user_input`
  - `cannot_answer`

### `answer`
- 根據工具結果產生最終回答。
- 如果有 `read_file` / `read_excel_full`，會用完整 evidence 做回答。
- 如果只查到檔名或候選檔，會用摘要式回答。

### `followup`
- 純程式產生追問。
- 目標是最少字數補齊最大缺口。

### `auto_read`
- 當已找到候選檔案，但 LLM 沒有自己去讀時，直接補讀。
- 這是防止流程停在「找到但沒讀」的保護機制。

## 4. 你可以怎麼理解這套設計

這不是單純的「一個 prompt 叫模型自己想」。
而是：

```text
使用者問題
→ 狀態機路由
→ 工具搜尋
→ 規則驗證
→ 補讀 / 追問 / 回答
```

這樣做的目的，是把 Excel 搜尋這種容易出錯的任務，拆成可控步驟。

## 5. 對照實作位置

- `agent/lc_agent.py`：主流程、路由、狀態、工具執行
- `tools/lc_tools.py`：工具定義
- `prompts/lc_clarifier.py`：問題是否可搜尋
- `prompts/lc_reflector.py`：資料是否足夠
- `prompts/lc_answer.py`：最終回答生成
- `api/chat.html`：右側 log 與互動 UI
- `api/graph.html`：流程圖與節點 log


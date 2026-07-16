# Agent 準確率改善優化清單

本文件整理目前 `excel_serch` 專案中，針對 Agent 搜尋、判斷、讀檔、回答與測試流程可改善的項目。目標是降低 LLM 猜測、減少錯誤檔案/錯誤列命中，並讓多輪對話更穩定。

## 優先級 P0：建議優先處理

### 1. Tool Result 結構化

- 狀態：已初步完成
- 影響範圍：`tools/lc_tools.py`、`agent/lc_agent.py`、`prompts/lc_reflector.py`
- 目前問題：
  - `execute_node` 目前主要保存 `content` / `summary` 文字。
  - `lc_reflector.py` 內已有讀取 `data` 的邏輯，但實際 tool result 並沒有穩定提供結構化 `data`。
  - Reflector 只能從「找到」「找不到」等自然語言字串判斷，容易誤判。
- 建議做法：
  - 每個工具除了人類可讀文字外，也回傳結構化欄位。
  - 建議欄位：
    - `status`: `ok` / `empty` / `error`
    - `tool`
    - `file_path`
    - `candidates`
    - `hits`
    - `matched_keywords`
    - `sheet_name`
    - `row_count`
    - `error`
  - `reflect` 與 route decision 優先讀結構化欄位，LLM 只負責語意輔助判斷。
- 已完成內容：
  - 新增 `run_structured_tool()` 作為 agent 使用的結構化工具入口。
  - 既有 LangChain tool wrapper 保持回傳文字，避免破壞現有測試與 UI。
  - `execute_node` / `auto_read_node` 會保存 `status`、`content`、`data`。
  - 候選檔案計數與追問邏輯優先讀 `data.candidates`。
  - Reflector 摘要與覆蓋度檢查開始讀取 `candidate_count`、`total_hits`、`found` 等結構化欄位。
- 預期效果：
  - 降低 reflector 誤判。
  - 更容易判斷「找到候選但尚未讀取」、「已讀但無命中」、「多候選需追問」。
  - 測試可以更精準驗證 agent 行為。
- 驗證方式：
  - 新增測試確認 `search_content` 找到候選時，tool result 包含 `candidates`。
  - 新增測試確認 `read_file` 命中時，tool result 包含 `hits` 與 row/cell 位置。
  - 確認 reflector 不再只依賴文字中的「找到」判斷。

### 2. 修正 `read_file` 定點讀取的 SQL hits 查詢

- 狀態：已完成
- 影響範圍：`tools/lc_tools.py`、`tools/sql_search.py`
- 目前問題：
  - `search_content` 可用 project 過濾候選檔案。
  - 但 `read_file` 內部為了取得精確命中位置，重新呼叫 `search_candidate_files(kw, limit=20)`，沒有沿用 project 或 exact `file_path`。
  - 若跨專案有大量同關鍵字命中，正確檔案可能被候選池擠出，導致拿不到 hits，最後退回全檔摘要。
- 建議做法：
  - 新增 SQL 函式，例如 `get_hit_locations_for_file(file_path, keywords)`。
  - `read_file(file_path, keywords)` 應直接用 exact `file_path` 查命中位置，而不是重新做候選檔案搜尋。
- 已完成內容：
  - 已新增 `get_hit_locations_for_file(file_path, keywords)`。
  - `read_file_structured()` 已改為用 exact `file_path` 查 SQL hits。
- 預期效果：
  - 定點讀取更穩定。
  - 降低跨專案干擾。
  - 減少不必要的全檔讀取與 context 浪費。
- 驗證方式：
  - 對同一關鍵字跨多專案命中的情境建立測試。
  - 確認 `read_file` 對指定 `file_path` 一定能取回該檔案內的 hits。

### 3. 多輪追問優先使用已讀檔案

- 狀態：已初步完成
- 影響範圍：`agent/lc_agent.py`
- 目前問題：
  - 測試中已有已知問題：「讀檔後追問細節應從記憶回答」。
  - 使用者已讀過某檔案後，再問「裡面的 R&D head 是誰？」時，agent 可能重新搜尋，而不是針對上一份檔案讀取。
- 建議做法：
  - 在進入 `think` 前加入 deterministic routing 或 context rule。
  - 若 session context 有 `last_file_path`，且當前問題包含「裡面」、「這份」、「這個檔案」、「它」等延續指代，優先對 `last_file_path` 執行 `read_file` 或 `read_excel_full`。
  - 可加入簡單 keyword extraction，例如：
    - `R&D head` → `["R&D Head", "RD Head", "R&D", "Head"]`
    - `PM` / `Project Manager` → `["PjM", "PM", "Project Manager"]`
- 已完成內容：
  - 新增 `resolve_context` graph 節點，接在 `clarify` 後、`think` 前。
  - 若使用者回答「第1個 / 1 / 選1」，會直接解析上一輪候選清單並產生 `read_file` 或 `read_excel_full` tool call。
  - 若使用者使用「裡面 / 這份 / 這個檔案 / 它」等指代詞，且 session context 有 `last_file_path`，會優先對目前檔案產生 tool call。
  - 已加入常見追問 keyword expansion，例如 `R&D Head`、`Project Manager`、`ME`、`EE`、`SW`、`FW`。
  - Context injection 會顯示上一輪搜尋關鍵字，讓未被 deterministic route 命中的情境也更容易接上文。
- 預期效果：
  - 多輪對話穩定度大幅提升。
  - 減少不必要的重新搜尋。
  - 使用者選定檔案後，後續追問更符合直覺。
- 驗證方式：
  - 修復並啟用既有多輪測試：
    - 第 1 輪讀 Team Roster。
    - 第 2 輪問「裡面的 R&D head 是誰？」。
    - 預期不重新搜尋，且回答包含正確人名。

## 優先級 P1：建議第二階段處理

### 4. Answer 後加入結構化 Verifier

- 狀態：待處理
- 影響範圍：`agent/lc_agent.py`、`prompts/lc_answer.py`
- 目前問題：
  - 目前用 `_answer_is_uncertain()` 檢查回答是否包含「找不到」「無法確認」等片語。
  - 這種方式容易漏判，也可能誤判正確摘要中的局部缺資料描述。
- 建議做法：
  - 在 `answer_node` 後新增 verifier。
  - Verifier 輸出結構化結果：
    - `answer_supported`: boolean
    - `cited_rows`: list
    - `missing_evidence`: string
    - `should_follow_up`: boolean
  - 若答案沒有任何 evidence 支撐，要求重新回答或改成追問。
- 預期效果：
  - 降低幻覺。
  - 確保答案真的對應 Excel evidence。
  - 對論文中「可信任回答」設計也更容易說明。
- 驗證方式：
  - 建立測試確認答案必須包含來源 row/cell。
  - 建立測試確認 evidence 不足時不產生肯定回答。

### 5. Query Planner / Synonym Expansion 獨立化

- 狀態：待處理
- 影響範圍：`agent/lc_agent.py`、`prompts/`、可能新增 `agent/query_planner.py`
- 目前問題：
  - 搜尋策略分散在 system prompt、`_ABBREV_MAP`、clarifier 與 LLM tool call 中。
  - 縮寫、職稱、文件類型的轉換不夠集中，難以測試。
- 建議做法：
  - 新增 query planner，輸出：
    - `project`
    - `intent`
    - `filename_keywords`
    - `content_keywords`
    - `field_constraints`
    - `preferred_tool`
  - 將常見企業文件用語集中管理，例如：
    - `Project Manager` → `PjM`, `PM`
    - `R&D Head` → `RD Head`, `R&D`, `Head`
    - `Mechanical Engineer` → `ME`
    - `Electrical Engineer` → `EE`
- 預期效果：
  - 搜尋 query 更穩定。
  - 減少 LLM 每次自行猜工具參數。
  - 更容易擴充新專案、新文件類型、新縮寫。
- 驗證方式：
  - 對 query planner 做單元測試。
  - 確認同義詞展開後能命中實際 Excel 欄位值。

### 6. 搜尋排序加入欄位語意權重

- 狀態：待處理
- 影響範圍：`tools/sql_search.py`、資料庫索引或匯入流程
- 目前問題：
  - 目前 `sql_search.py` 已使用飽和密度分數，能避免大型檔案因大量噪音命中而排名過高。
  - 但搜尋仍主要依 cell 值命中，尚未充分考慮命中欄位的語意。
- 建議做法：
  - 建立或推導欄位語意資訊，例如：
    - 命中是否在表頭列。
    - 命中是否在 `Owner` / `Role` / `Function` / `Status` / `Description` 等欄位。
    - 命中列與疑似表頭列的距離。
  - rerank 時提高關鍵欄位命中的權重。
- 預期效果：
  - 對人名、職稱、狀態、風險欄位的搜尋更準。
  - 減少 email、備註、歷史紀錄中出現同字串造成的噪音。
- 驗證方式：
  - 對 `R&D Head`、`ME 成員數量`、`Closed risk` 等查詢建立排序測試。
  - 確認正確文件與正確 sheet 排在前面。

## 優先級 P2：測試與可靠性強化

### 7. 擴充 Agent 測試驗證項目

- 狀態：待處理
- 影響範圍：`tests/test_cases.json`、`tests/test_agent.py`
- 目前問題：
  - 現有測試多數檢查工具是否被呼叫、答案是否包含某些關鍵字。
  - 對「是否引用正確 row/cell」、「是否把命中數誤當答案」、「是否正確追問」的檢查仍不足。
- 建議做法：
  - 新增測試類型：
    - `expect_source_row`
    - `expect_source_cell`
    - `expect_tool_sequence`
    - `expect_no_research_after_file_selected`
    - `expect_followup_when_multiple_candidates`
    - `expect_auto_read_when_single_candidate`
  - 對多輪對話加強檢查工具序列。
- 預期效果：
  - 更容易抓到 agent 行為回歸。
  - 修改 prompt 或工具後能快速確認準確率是否下降。
- 驗證方式：
  - 將既有已知問題轉成 failing regression test。
  - 修復後要求 CI 或手動測試通過。

### 8. 將「不能直接回答沒有」改成程式規則

- 狀態：待處理
- 影響範圍：`agent/lc_agent.py`、`prompts/lc_reflector.py`
- 目前問題：
  - System prompt 已要求不能在沒搜尋時回答「沒有」。
  - 但仍主要依賴 LLM 遵守。
- 建議做法：
  - 若本輪沒有任何 tool result，且 answer 包含「沒有」「找不到」「未找到」，直接改 route 到搜尋或追問。
  - 若只做過 `search_filename` 且無結果，強制執行 `search_content`。
- 預期效果：
  - 降低模型過早放棄。
  - 提升 recall。
- 驗證方式：
  - 保留並擴充「search_filename 找不到應繼續用 search_content」回歸測試。

### 9. 完整檔案摘要的 context 策略可再分層

- 狀態：✅ 已完成（2026-06-16，兩階段讀取 + 回答階段不再硬砍列）
- 影響範圍：`prompts/lc_answer.py`、`tools/excel_reader.py`、`tools/lc_tools.py`、`agent/lc_agent.py`
- 原問題：
  - `read_excel_full` 會受 `max_cells` 與 answer context 壓縮限制。
  - 大型 Excel 可能只保留前段資料或摘要，導致答案不完整。
  - 實測主因是回答階段 `_compact_full_excel_text`：不論長度，每-sheet 固定砍成前 ~8 列
    （Master Tracker 578 列 → 0 列、Deneb Change log 62 列 → 3 列）。
- 已實作：
  - Stage 1：`read_excel_full(file_path)` 對大檔改回傳「Sheet 結構地圖」
    （`build_sheet_map`/`format_sheet_map_text`，`read_mode="sheet_map"`，門檻見 `lc_tools._is_large_for_full_read`）。
  - Stage 2：agent 依問題用 `read_excel_full(sheet_name=..., start_row/end_row)` 深讀；
    路由由 `_pending_sheet_map_path` + `route_after_auto_read` 保證「拿到地圖必先深讀、不拿目錄硬答」。
  - 回答階段：深讀長度 ≤ `FULL_EXCEL_PASSTHROUGH_LIMIT`(8000) 原文直送不壓縮；
    需壓縮時移除「固定 8 列」與「單一 sheet 仍套 900 字上限」兩個會丟列的限制。
- 實測效果（num_ctx=4096 下）：
  - 小/中檔（如 MA9322 17 列）→ 回答階段 100% 保留。
  - 密集大表深讀（OPL）：R1-15 全留；R1-30 由 4 列回升到 26 列；整 sheet 由 0 列回升到 19 列（受 6500 字答案預算物理上限）。
- 已知殘留：單一「超密集」sheet（每列數百字）仍受 num_ctx=4096 限制，需靠 start_row/end_row 分頁；
  地圖已提供列數讓 agent 分頁。
- 驗證方式：
  - 使用多 sheet、大 row count 的 Excel 建立摘要測試。
  - 確認回答能涵蓋正確 sheet，而不是只根據前幾列。

## 建議實作順序

1. 修正 `read_file` exact `file_path` hits 查詢。
2. Tool result 結構化。
3. Reflector 改讀結構化欄位。
4. 多輪追問優先使用 `last_file_path`。
5. 擴充 regression tests。
6. 新增 answer verifier。
7. Query planner / synonym expansion 獨立化。
8. 搜尋排序加入欄位語意權重。

## 建議成功指標

- 多輪追問不再錯誤重新搜尋。
- 找到多個候選時穩定追問使用者選擇。
- 找到唯一候選時能穩定自動讀取。
- 回答能引用正確 sheet / row / cell。
- 問數量時不把關鍵字命中數當作答案。
- 找不到檔名時會自動改搜內容。
- 大型 Excel 不因 context 截斷而產生不完整或錯誤摘要。

# 2026-06-17 Context State Optimization Notes

## 背景

本輪優化聚焦在多輪對話的上下文接續問題。

原始問題是：Agent 在上一輪已經列出候選檔案並要求使用者選擇後，使用者回覆「第1個」「這份」「Team List 裡...」等延續語句時，系統有時沒有接續上一輪狀態，而是重新搜尋檔案，導致目前檔案被錯誤覆蓋。

典型案例：

- 已找到 `Hibiscus 2_Risk Assessment.xlsx` 後，使用者要求完整摘要，Agent 又回到「請選檔案」。
- 已鎖定 `Hibiscus 2_OPL.xlsx` 後，使用者問 `Team List 裡，R&D Sponsor 是誰？`，Agent 重新搜尋 `Team Roster`，並污染 `last_file_path`。

## 已完成改動

### 1. 候選檔案選擇狀態保護

修改檔案：

- `agent/lc_agent.py`

重點：

- 新增 `_format_candidate_selection_question()`，用一致格式重列候選檔案。
- `candidate_resolve_node()` 若無法判斷使用者選哪個候選，不再退回一般 `think`。
- 候選解析不清時直接回 `follow_up`，維持「等待使用者選檔」狀態，避免模型自行重新搜尋。
- `candidate_resolve_node()` 呼叫 LLM resolver 失敗時，會 fallback 成 unclear 並重列候選，不讓流程中斷。

效果：

- 使用者選候選檔後，系統不會輕易掉回一般搜尋。
- 對「第1個沒錯，給我完整檔案摘要」這類回覆更穩定。

### 2. Sheet map 自動二階段深讀

修改檔案：

- `agent/lc_agent.py`

重點：

- `read_excel_full` 對大檔會先回傳 `read_mode="sheet_map"`。
- 新增邏輯：若 sheet map 只有一個 sheet，`auto_read_node()` 會直接用 `read_excel_full(file_path, sheet_name=...)` 深讀該 sheet。
- 抽出 `_run_auto_tool_call()`，統一 auto-read 執行與 session context 更新。

效果：

- `Hibiscus 2_Risk Assessment.xlsx` 這類單一 sheet 大檔，選檔後能自動完成 map -> sheet full read。
- Q7「我想要這份檔案的整體摘要」不再回「找到 1 個檔案，請選編號」。

### 3. 02 OPL 測試方法改為 context-lock 測試

修改檔案：

- `test_results/Hibiscus2_上下文測試題目/run_02_OPL_retest.py`

新流程：

1. `S1` 先探索 OPL 檔案，不計分。
2. `S2` 明確選擇 `第1個，就是 Hibiscus 2_OPL.xlsx`，要求列出 Sheet。
3. 測試檢查 `_session_context` 是否鎖定：
   - `last_file_name = Hibiscus 2_OPL.xlsx`
   - `last_file_path = .../Hibiscus 2_OPL.xlsx`
4. 後續正式題目每題都檢查：
   - 是否仍鎖在 `Hibiscus 2_OPL.xlsx`
   - 是否呼叫了 `search_filename` / `search_content` / `list_files`
   - 若正式題重新搜尋檔案，標記 `[lock] FAIL`

目的：

- 測試重點改成「先鎖定正確檔案，再檢查後續追問是否留在該檔案內」。
- 這比較符合實際使用者行為，也能精準抓到上下文狀態污染。

### 4. 將結構化 Sheet 資料提升到跨輪 session context

修改檔案：

- `agent/lc_agent.py`

新增/擴充 session context：

- `current_file`
- `last_file_sheets`
- `last_read_sheet`

來源：

- `read_excel_full` 的 `data["sheets"]`
- `query_excel` 的 `data["all_sheets"]`
- `query_excel` 的 `data["columns"]`
- `read_excel_full` / `query_excel` 的 `sheet_name` / `sheet`

目標資料型態範例：

```python
ctx["current_file"] = {
    "file_name": "Hibiscus 2_OPL.xlsx",
    "file_path": ".../Hibiscus 2_OPL.xlsx",
    "project": "Hibiscus2",
    "sheets": [
        {
            "sheet_name": "Team List",
            "total_rows": 47,
            "headers": ["RC Team", "Name/Dept.", "Location"],
        },
        {
            "sheet_name": "OPL_Camera",
            "total_rows": 209,
            "headers": ["No.", "Date", "Type", "Topic", "PIC", "Status", "ETA", "Remark"],
        },
    ],
    "last_read_sheet": "Team List",
}
```

效果：

- 結構化 tool output 不再只停留在單輪 `tool_results`。
- 後續輪次可以用 session state 判斷目前檔案有哪些 sheet。

### 5. Context injection 顯示目前檔案 Sheet

修改檔案：

- `agent/lc_agent.py`

新增注入內容：

- `[目前檔案的 Sheet] Team List, OPL_Camera, ...`
- `[上一個讀取 Sheet] Team List`

目的：

- 若流程落回 LLM，也能明確看到目前已鎖定檔案與可用 sheet。
- 降低 LLM 把 sheet name 誤解成新檔案類型的機率。

### 6. 通用 Sheet reference routing

修改檔案：

- `agent/lc_agent.py`

新增邏輯：

- `_match_known_sheet(question, ctx)`
- `_sheet_reference_needs_structured_query(question)`

行為：

- 若已鎖定檔案，且問題明確提到目前檔案內的 sheet name：
  - 不允許走 `search_filename` / `search_content`
  - 留在 `last_file_path` 內處理
- 計數/列舉/狀態類問題走 `query_route`
- 一般查人名/地點/描述類問題優先 `read_excel_full(file_path, sheet_name=...)`

例子：

- `Team List 裡，R&D Sponsor 是誰？他在哪個地點？`
  - 命中 `Team List`
  - 留在 `Hibiscus 2_OPL.xlsx`
  - 讀取 `Team List` sheet
- `OPL_Camera 這個 Sheet 裡，目前狀態是 Open 的項目有幾項？`
  - 命中 `OPL_Camera`
  - 走 `query_excel(file_path=..., sheet_name="OPL_Camera")`

### 7. query_route 支援強制 sheet_name

修改檔案：

- `agent/lc_agent.py`

重點：

- `query_route_node()` 會讀取 `context_resolution["sheet_name"]`。
- 若使用者明確提到某個 sheet，prompt 會要求 query_excel 必須帶 `sheet_name`。
- `execute_node()` 也加保護：如果 context 已鎖定 sheet，而 LLM 忘記帶 `sheet_name`，會自動補上。

效果：

- 已命中 sheet 的查表問題不會被 `describe_for_query()` 自動挑錯 sheet。

## 驗證結果

### 01 Risk Assessment

使用：

```bash
python test_results/Hibiscus2_上下文測試題目/eval_01_risk_assessment.py
```

結果：

- 檢索正確率：`10/10`
- 工具序列正確率：`9/9`
- 自動判分答案正確率：`4/6`
- 人工複查後：基本上 `8/10`

已改善：

- Q7 整體摘要不再停在「請選檔案」。
- 選檔後能正確進入 `read_excel_full` 兩階段讀取。

殘留：

- Q4 漏講 `Risk Index = 16`。
- Q8 沒穩定接回「摘要裡 Risk Index 最高那筆 ID 8」。

### 02 OPL

使用：

```bash
python test_results/Hibiscus2_上下文測試題目/run_02_OPL_retest.py
```

測試方法已改成 context-lock。

目前觀察：

- `S2` 能成功鎖定 `Hibiscus 2_OPL.xlsx`。
- 正式題不再重新搜尋檔案，`[used_file_search] False`。
- Q1/Q2 能維持 `[lock] PASS`。

仍需修：

- `Team List` 題雖然已經不重搜，但答案仍可能不準。
- 原因從「檔案鎖定錯誤」轉為「sheet 內查詢/欄位映射不穩」。
- 無明確 sheet 的題目，如 `Lens selection...`，仍可能由 LLM 選錯 sheet。

## 目前設計判斷

這輪修正不是針對 OPL 寫死規則，而是開始把 tool 結構化輸出提升成通用跨輪狀態。

方向是正確的，但目前只是第一版：

- 已能保存目前檔案與 sheet list。
- 已能攔截明確 sheet reference。
- 尚未完整處理「語意選 sheet」與「上一輪 row/entity 記憶」。

## 追加更新：Sheet 語意路由第一版

本輪後續又加入了第一版通用 Sheet 語意路由。

### 新增內容

- `_infer_sheet_from_question(question, ctx)`
  - 根據目前檔案的 sheet name / headers / 使用者問題語意打分。
  - 例如：
    - `Sponsor / PM / CPT / R&D / Location` -> 偏向 Team 類 sheet。
    - `Open / Closed / Status / Topic / PIC / Remark / Lens selection` -> 偏向 OPL / tracker 類 sheet。
    - `Cost / Budget / PPC / Forecast / Tooling` -> 偏向成本相關 sheet。
- `_SHEET_SEMANTIC_SIGNALS`
  - 集中管理 sheet 語意訊號，不直接寫死某一個檔案。
- `last_sheet_query` / `last_sheet_read`
  - 若上一輪已讀某個 sheet，下一輪是表格延續題，優先留在上一個 sheet。
- 修正 `_match_known_sheet()`
  - 短 sheet 名如 `EC` 不再用 substring 命中，避免把 `selection` 裡的 `ec` 誤判成 `EC` sheet。

### 最新 02 OPL 測試結果

使用：

```bash
python test_results/Hibiscus2_上下文測試題目/run_02_OPL_retest.py
```

結果摘要：

- `S2` 成功鎖定 `Hibiscus 2_OPL.xlsx`。
- 正式 Q1-Q8 全部 `[lock] PASS`。
- 正式題均未再呼叫 `search_filename` / `search_content` / `list_files`。
- `Team List` 題已能留在 `Team List` sheet。
- `Lens selection` 題已能留在 `OPL_Camera` sheet，不再誤選 `EC`。

逐題複查：

- Q1 `R&D Sponsor`：對，Sun Marty / Taipei。
- Q2 `CPT PM`：對，Derkx Bart / Eindhoven。
- Q3 `Open 項目`：大方向對，鎖定 `OPL_Camera`，回 25 項 Open。
- Q4 `Lens selection 負責人/狀態`：部分對，正確鎖定 `OPL_Camera`，狀態 Closed，PIC 回答仍可能漏 Bart。
- Q5 `Lens selection 最後決定用哪款 Lens`：仍不準，需 row/entity + Remark 欄深讀。
- Q6 `整體 OPL 摘要`：仍偏向上一個 sheet，未真正整份摘要。
- Q7 `Cost/Budget 相關 sheet`：部分對，能導到 Cost Driver，但未完整列出 PPC / Target PPC and forecast / Tooling cost。
- Q8 `回到 Team List Business Sponsor`：對，Rybakov Dmitry / Eindhoven。

結論：

- 檔案鎖定問題已明顯改善。
- 明確 sheet 與多數語意 sheet 路由已有效。
- 下一個瓶頸轉為：
  - row/entity 記憶
  - 特定欄位深讀，例如 Remark
  - 多 sheet 探索型問題需回到 sheet map，而不是只挑單一 sheet

## 下一步建議

### P0：改善 sheet 內查詢

目前 `query_route` 仍可能產生錯誤 filters，例如把 `R&D Sponsor` 放到錯欄位。

建議：

- 對小型 sheet 或人員表，優先用 `read_excel_full(sheet_name=...)` 再 answer。
- 對計數/狀態/列舉才用 `query_excel`。
- 若 `query_excel` 回「資料中未找到」，可 fallback 到 `read_excel_full(sheet_name=...)`。

### P1：語意選 sheet planner

無明確 sheet name 時，例如：

- `目前狀態是 Open 的項目有幾項？`
- `Lens selection 這個項目的負責人是誰？`

應根據 sheet headers 選 sheet：

- headers 包含 `Topic`, `PIC`, `Status`, `Remark` -> `OPL_Camera`
- headers 包含 `Sponsor`, `Name/Dept.`, `Location` -> `Team List`

這應該用結構化 sheet headers，而不是寫死檔案名稱。

### P2：上一輪 entity / row 記憶

例如：

- `剛剛提到的 Lens selection，最後決定用哪一款 Lens？`
- `摘要裡提到 Risk Index 最高的那筆，它的 Response Plan 是什麼？`

需要保存：

```python
last_answer_entities = [
    {
        "type": "topic",
        "value": "Lens selection",
        "sheet": "OPL_Camera",
        "row": 12,
    }
]
```

後續追問即可回到同一 row / sheet，而不是重新搜尋或猜測。

## 注意

本輪修改後，`02` 測試已經能準確揭露新的瓶頸：

- 以前是「檔案鎖定會跑掉」。
- 現在主要變成「鎖定檔案後，sheet 內查詢與語意選 sheet 還不夠穩」。

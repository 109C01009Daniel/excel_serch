# 測試題目 02 — OPL（Open Point List，多 Sheet）

**檔案名稱**：`Hibiscus 2_OPL.xlsx`
**檔案路徑**：`/var/www/html/cctai.com/product/excel_bosch/Sharepoint/20260115_sharepoint/Hibiscus2 - Documents/01_Project_Management/Hibiscus 2_OPL.xlsx`

**內容方向**：共 21 個 Sheet（Team List、OPL_Camera、project log、CTN、Target PPC and forecast、PPC、EC、RFQ Checklist、Cost Driver、LL OPL、ID、Milestones、FW Checklist、OPT、A Run FW Features、shipping log、Approbation、QIG,safety manual、LL、IPS&MP、Tooling cost）。
- 「Team List」：RC Team / CPT Team 人員角色與地點
- 「OPL_Camera」：議題追蹤，欄位 No./Date/Type/Topic/PIC/Status/ETA/Remark

**測試方式**：依序提問，後面題目刻意延續前一題的結果（測試上下文連貫性 / clarifier 延續性修正 / mode=hits 與 mode=full_summary 切換）。

---

### Q1
**問題**：Hibiscus2 的 OPL（Open Point List）檔案在哪裡？裡面大概有哪些 Sheet？

<details>
<summary>▶ 答案</summary>

`01_Project_Management/Hibiscus 2_OPL.xlsx`，共 21 個 Sheet，包含 Team List、OPL_Camera、project log、CTN、Target PPC and forecast、PPC、EC、RFQ Checklist、Cost Driver、LL OPL、ID、Milestones、FW Checklist、OPT、A Run FW Features、shipping log、Approbation、QIG,safety manual、LL、IPS&MP、Tooling cost。

</details>

**測試重點**：多 Sheet 檔案的探索（list_files / read_excel_full 摘要）

---

### Q2
**問題**：Team List 裡，R&D Sponsor 是誰？他在哪個地點？

<details>
<summary>▶ 答案</summary>

Sun Marty (BT-VS/ETW)，地點：Taipei

</details>

**測試重點**：特定欄位定位（Team List Sheet）

---

### Q3
**問題**：Core Project Team（CPT）裡的 PM（Product Manager）是誰？

<details>
<summary>▶ 答案</summary>

Derkx Bart (BT-VS/MKP-XSE2)，地點：Eindhoven

</details>

**測試重點**：同一 Sheet 中不同區塊（Review Committee vs Core Project Team）的查找

---

### Q4
**問題**：OPL_Camera 這個 Sheet 裡，目前狀態是 Open 的項目有幾項？分別是什麼主題？

<details>
<summary>▶ 答案</summary>

例如（依 R6-R15 範圍）：
- #2 project charter（Bart，Open）
- #8 Project budget（Eunice，Open）
- #10 Benchmarking study of competing products - ENG（Bart/Rick，Open）

（完整數量需 Agent 掃描整個 OPL_Camera Sheet 後回報）

</details>

**測試重點**：計數 + 列舉（Status 欄篩選）

---

### Q5
**問題**：「Lens selection」這個項目的負責人是誰？目前狀態是什麼？

<details>
<summary>▶ 答案</summary>

#7 Lens selection，PIC：Bart / Eunice，Status：Closed

</details>

**測試重點**：特定列查找（Topic 欄關鍵字搜尋）

---

### Q6
**問題**：剛剛提到的 Lens selection，最後決定用哪一款 Lens？

<details>
<summary>▶ 答案</summary>

[1218] Confirmed Evetar E3746 as lens for H2

</details>

**測試重點**：延續性問題 — 依賴 Q5 的項目，需讀取 Remark 欄較深的備註內容

---

### Q7
**問題**：我想看一下這份 OPL 檔案的整體重點摘要。
**測試重點**：mode=full_summary（多 Sheet 檔案的摘要產生方式）

---

### Q8
**問題**：摘要裡提到負責最多項目的人是誰？
**測試重點**：延續性問題 — 摘要中的人員（PIC）分布彙整是否正確（避免 LLM 計數錯誤）

---

### Q9
**問題**：它裡面有沒有跟 Cost 或 Budget 相關的 Sheet？內容大概是什麼？

<details>
<summary>▶ 答案</summary>

有，例如「Cost Driver」「Tooling cost」「PPC」「Target PPC and forecast」等 Sheet。

</details>

**測試重點**：代名詞「它」延續性 + 探索其他未被提及的 Sheet

---

### Q10
**問題**：回到一開始問的 Team List，Business Sponsor 是誰？

<details>
<summary>▶ 答案</summary>

Rybakov Dmitry (BT-VS/MKP-XSE)，地點：Eindhoven

</details>

**測試重點**：長距離上下文回溯（測試 session 記憶是否能跨多輪對話保留 Team List 的內容）

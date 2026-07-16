# 測試題目 01 — Risk Assessment（風險登記表）

**檔案名稱**：`Hibiscus 2_Risk Assessment.xlsx`
**檔案路徑**：`/var/www/html/cctai.com/product/excel_bosch/Sharepoint/20260115_sharepoint/Hibiscus2 - Documents/01_Project_Management/Hibiscus 2_Risk Assessment.xlsx`

**內容方向**：單一 Sheet「Risk Assessment」，表頭在 R13（ID / Date Identified / Risk Status / Risk or Opportunity / Category / Owner / Trigger Event / Description / Probability / Impact / Risk Index / Response Strategy / Response Plan ...），共 12 筆 Open、0 筆 Closed。

**測試方式**：依序提問，後面題目刻意延續前一題的結果（測試上下文連貫性 / clarifier 延續性修正 / mode=hits 與 mode=full_summary 切換）。

---

### Q1
**問題**：Hibiscus2 專案有沒有風險評估（Risk Assessment）相關的文件？
**測試重點**：search_filename / list_files

---

### Q2
**問題**：這份 Risk Assessment 的 PjM（專案經理）是誰？最後更新日期是什麼時候？

<details>
<summary>▶ 答案</summary>

PjM：Eunice Hsiao
最後更新日期：2025-12-09

</details>

**測試重點**：讀取檔案頂部 metadata 區塊（非表格主體）

---

### Q3
**問題**：目前 Open 的風險或機會總共有幾筆？Closed 的有幾筆？

<details>
<summary>▶ 答案</summary>

Open：12 筆，Closed：0 筆

</details>

**測試重點**：計數規則（不可直接用「關鍵字命中列數」當答案）

---

### Q4
**問題**：Risk Index（風險指數）最高的是哪一筆？問題內容是什麼？

<details>
<summary>▶ 答案</summary>

ID 8（R21），Risk Index = 16，Owner：Rick
Trigger：Thermal issue (indoor) — IF 5mm 增高後熱測試失敗 → 需技術方案調整 → 導致額外 A2 run 並延誤 QG1

</details>

**測試重點**：跨列比較找最大值（K 欄 Risk Index）

---

### Q5
**問題**：Rick 是哪幾筆風險的 Owner？這些風險的 Category 分別是什麼？

<details>
<summary>▶ 答案</summary>

Rick 為 Owner（含與 Bart 共同負責）的項目：
- ID 2：Cost（Opportunity）
- ID 3：Cost
- ID 7：Time
- ID 8：Time
- ID 9：Quality
- ID 11：Time

</details>

**測試重點**：search_content + 多筆彙整列舉

---

### Q6
**問題**：針對剛剛 Rick 負責的這幾筆，Response Strategy 大多是 Mitigate 還是 Avoid？

<details>
<summary>▶ 答案</summary>

多數為 Mitigate（ID 2、7、8、9、11），僅 ID 3（Thermal issue outdoor）為 Avoid。

</details>

**測試重點**：延續性問題 — 依賴 Q5 的結果集合再做欄位彙整

---

### Q7
**問題**：我想要這份檔案的整體摘要，重點講給我聽。
**測試重點**：mode=full_summary（檔案主題、規模統計、高風險細節、整體趨勢）

---

### Q8
**問題**：摘要裡提到 Risk Index 最高的那筆，它的 Response Plan 詳細寫了什麼？

<details>

<summary>▶ 答案</summary>

ID 8 的 Response Plan：
1. ODM to provide alternative proposal before awarding to avoid PPC increase after awarding (thermal simulation)
2. per-alignment for the worst case solution between ENG and MKP --> 123mm

</details>

**測試重點**：延續性問題 — 摘要內容 + Q4 結果交叉引用，需回頭讀取特定列細節

---

### Q9
**問題**：這份風險評估表裡，有沒有任何屬於「Opportunity」（機會）而不是「Risk」（風險）的項目？是哪一筆？

<details>
<summary>▶ 答案</summary>

有，ID 2（Digital rotate，Owner：Rick/Bart，Category：Cost）。

</details>

**測試重點**：篩選特定欄位值（Risk or Opportunity 欄）

---

### Q10
**問題**：那這份檔案的 Contingency Budget 是多少？

<details>
<summary>▶ 答案</summary>

0（Initial Contingency Budget 也是 0）

</details>

**測試重點**：代名詞「這份檔案」延續性 + 提取冷門 metadata 欄位（I4/J4）

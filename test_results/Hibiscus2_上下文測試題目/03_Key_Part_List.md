# 測試題目 03 — Key Part List（關鍵零件 / BOM）

**檔案名稱**：`Hibiscus 2_key_part_list_20251008.xlsx`
**檔案路徑**：`/var/www/html/cctai.com/product/excel_bosch/Sharepoint/20260115_sharepoint/Hibiscus2 - Documents/04_Engineering/4.01_SRS/Hibiscus 2_key_part_list_20251008.xlsx`

**內容方向**：單一 Sheet「工作表1」，表頭在 R2（Item / Function / Brand / Part number / Note），共 15 項零件。

**測試方式**：依序提問，後面題目刻意延續前一題的結果（測試上下文連貫性 / clarifier 延續性修正 / mode=hits 與 mode=full_summary 切換）。

---

### Q1
**問題**：Hibiscus2 專案有沒有關鍵零件清單（Key Part List / BOM）的文件？
**測試重點**：search_filename / 檔名搜尋

---

### Q2
**問題**：這份檔案裡總共列出幾項關鍵零件？

<details>
<summary>▶ 答案</summary>

15 項（R3-R17）

</details>

**測試重點**：列數計數

---

### Q3
**問題**：Sensor 這項用的是哪個品牌、哪個型號？

<details>
<summary>▶ 答案</summary>

品牌：OV，型號：12M: IMX676

</details>

**測試重點**：特定列查找（Function 欄關鍵字）

---

### Q4
**問題**：Lens 的型號目前是已經確定還是 TBD？

<details>
<summary>▶ 答案</summary>

TBD（Brand 與 Part number 皆為 TBD）

</details>

**測試重點**：特定欄位值判讀

---

### Q5
**問題**：哪些項目的 Brand 是 TI（Texas Instruments）？列出來。

<details>
<summary>▶ 答案</summary>

- Motor driver — DRV8830DRCR
- PWM Driver — LP5009RUKR
- Ethernet PHY — DP83867IRRGZ
- IR LED driver — TPS92200D2

</details>

**測試重點**：跨列篩選 + 列舉（Brand 欄）

---

### Q6
**問題**：剛剛列出的這些 TI 零件裡，有哪幾個的 Note 標示為 "Recommend" 而不是 "Specify"？

<details>
<summary>▶ 答案</summary>

僅 IR LED driver（TPS92200D2）為 Recommend；其餘三項（Motor driver、PWM Driver、Ethernet PHY）為 Specify。

（PoE PD chip 的 TPS2373-4 也是 Recommend，但其 Brand 為 TI — 若 Agent 在 Q5 漏掉它，可作為驗證資料完整性的線索）

</details>

**測試重點**：延續性問題 — 在 Q5 結果集合上再依 Note 欄篩選

---

### Q7
**問題**：這份檔案的整體摘要是什麼？（用途、內容、重點）
**測試重點**：mode=full_summary（單一簡單表格的摘要產生）

---

### Q8
**問題**：摘要中提到的 Gyro sensor，是哪個品牌、型號？

<details>
<summary>▶ 答案</summary>

品牌：Bosch，型號：BMI270

</details>

**測試重點**：延續性問題 — 摘要內容回查至原始列細節

---

### Q9
**問題**：這份檔案是哪一天更新的？

<details>
<summary>▶ 答案</summary>

2025-10-08（從檔名 `_20251008` 判斷）

</details>

**測試重點**：從檔名提取日期資訊

---

### Q10
**問題**：跟剛剛的 Sensor 相比，EEPROM 用的是哪個品牌？

<details>
<summary>▶ 答案</summary>

ST，型號：M24128-BFMC6TG（對照 Q3 的 Sensor 品牌 OV）

</details>

**測試重點**：延續性問題 — 跨欄位比較，需同時記得 Q3 與本題答案

# 測試題目 05 — Sample Allocation（樣品分配）

**檔案名稱**：`Sample alloaction-Hibiscus 2.xlsx`
**檔案路徑**：`/var/www/html/cctai.com/product/excel_bosch/Sharepoint/20260115_sharepoint/Hibiscus2 - Documents/01_Project_Management/Sample alloaction-Hibiscus 2.xlsx`

**內容方向**：共 5 個 Sheet：
- 「Summary」：樣品數量總表（A / C1 / C2 / D sample 等類型）
- 「Sample Allocation」：依 CTN（NDS-5804-F360 / NDS-5804-F360LE 等）分配樣品給各測試團隊（NUE / EIN / IQ test / image tuning / TP FW / ETW HW test / ETW EE / PMO / QR / SR / MKP / TGP）
- 「ShippingAddresses」：各地點（Nuernberg / Eindhoven / Taipei / Sofia / Munich ...）聯絡人與地址
- 「CTN」、「Sheet1」

**測試方式**：依序提問，後面題目刻意延續前一題的結果（測試上下文連貫性 / clarifier 延續性修正 / mode=hits 與 mode=full_summary 切換）。

---

### Q1
**問題**：Hibiscus2 有沒有樣品分配（Sample Allocation）相關的文件？
**測試重點**：search_filename / 檔名搜尋

---

### Q2
**問題**：這份檔案的 Summary 裡，列出了哪幾種 sample 類型（A / C1 / C2 / D）？

<details>
<summary>▶ 答案</summary>

A sample、C1 sample、C2 sample、D sample（另有 Indoor H1 / Outdoor H1 等對照數據）

</details>

**測試重點**：表格結構理解（合併儲存格表頭）

---

### Q3
**問題**：CTN #1（NDS-5804-F360）的 Description 是什麼？

<details>
<summary>▶ 答案</summary>

Fixed dome 12MP 360º

</details>

**測試重點**：特定列查找（Sample Allocation Sheet 中 CTN #1 區塊）

---

### Q4
**問題**：在 Sample Allocation 裡，CTN A（NDS-5804-F360）這組樣品，負責 NUE (PCBA) 測試的人是誰？

<details>
<summary>▶ 答案</summary>

Sting / Andreas

</details>

**測試重點**：跨欄位定位（多層合併儲存格表頭：I3=NUE(PCBA)，I4=Sting/Andreas）

---

### Q5
**問題**：剛剛提到的這個人，他是不是也負責其他 CTN（例如 #2 NDS-5804-F360LE）的 NUE 測試？

<details>
<summary>▶ 答案</summary>

是，CTN #2（NDS-5804-F360LE）的 NUE(PCBA) 測試同樣是 Sting/Andreas（I13=Sting/Andreas）。

</details>

**測試重點**：延續性問題 — 依賴 Q4 的人名做跨 CTN 區塊查找

---

### Q6
**問題**：ShippingAddresses 裡，Taipei 的聯絡人是誰？

<details>
<summary>▶ 答案</summary>

Arial Chen（Edward Chang 為地址欄內提到的另一聯絡資訊 +886(2)7734-9577）

</details>

**測試重點**：切換到另一個 Sheet 的特定欄位查找

---

### Q7
**問題**：我想要這份檔案的整體摘要，主要在講什麼？
**測試重點**：mode=full_summary（多 Sheet、含複雜表頭的摘要產生）

---

### Q8
**問題**：摘要裡提到的 ShippingAddresses，剛剛問的 Taipei 聯絡人完整地址是什麼？

<details>
<summary>▶ 答案</summary>

Edward Chang +886(2)7734-9577
Keenfinity Co., Ltd（晶飛凌股份有限公司）
4F, No. 90, Section 1, Jianguo North Road, Zhongshan District, Taipei City, Taiwan

</details>

**測試重點**：延續性問題 — 摘要 + Q6 交叉引用，需讀取較長的地址文字欄位

---

### Q9
**問題**：這份檔案裡的 CTN 這個 Sheet，跟 Sample Allocation 裡用的 CTN 編號是同一套嗎？大概記錄什麼內容？
**測試重點**：探索額外未被提及的 Sheet（CTN）

---

### Q10
**問題**：整體來說，Hibiscus2 目前規劃的 A sample 跟 D sample 數量，哪一個比較多？
**測試重點**：延續性問題 — 回到 Q2 提到的 sample 類型主題，做最終彙整比較

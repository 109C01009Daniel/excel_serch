# 測試題目 04 — Lessons Learned（經驗教訓清單，多 Sheet）

**檔案名稱**：`Lessons learn for Hibiscus 2 project start.xlsx`
**檔案路徑**：`/var/www/html/cctai.com/product/excel_bosch/Sharepoint/20260115_sharepoint/Hibiscus2 - Documents/10_Meetings/03_Core Project Team/01_Lessons learned/Lessons learn for Hibiscus 2 project start.xlsx`

**內容方向**：共 3 個 Sheet：
- 「Hibiscus 2」：表頭在 R5（Applicability / # / Project / Type / Sub-Type / Issue / root cause / Solution / Good practice / Impact / Status / Actions in Hibiscus 2），共 ~15 筆以上
- 「Sheet1」
- 「Raw data」：結構與「Hibiscus 2」相同，但最後一欄為「Actions in Nicosia」

**測試方式**：依序提問，後面題目刻意延續前一題的結果（測試上下文連貫性 / clarifier 延續性修正 / mode=hits 與 mode=full_summary 切換）。

---

### Q1
**問題**：Hibiscus2 有沒有「經驗教訓」（Lessons Learned）相關的文件？
**測試重點**：search_filename / 檔名搜尋

---

### Q2
**問題**：這份檔案裡，Type 是 EE 的項目有幾筆？

<details>
<summary>▶ 答案</summary>

3 筆：#1 HDMI Certificate、#5 PCBA impedance、#8 DDR (Reboot issue)

</details>

**測試重點**：特定欄位計數（Type 欄）

---

### Q3
**問題**：第3筆（# = 3）的 Issue 是什麼？對應的 Sub-Type 是什麼？

<details>
<summary>▶ 答案</summary>

Sub-Type：CMF design
Issue：Wrong colour of Bosch logo

</details>

**測試重點**：依編號（# 欄）定位列

---

### Q4
**問題**：關於 HDMI Certificate 這個議題，root cause 跟建議的 Solution 分別是什麼？

<details>
<summary>▶ 答案</summary>

root cause：No clear requirement in CRS
Solution：Request to define in CRS

</details>

**測試重點**：多欄位讀取（同一列多個欄位）

---

### Q5
**問題**：針對這個 HDMI 議題，在 Hibiscus 2 專案裡實際採取了什麼 Actions？

<details>
<summary>▶ 答案</summary>

1. covered HDMI in RFQ
2. planned in budget (5萬美?)
3. clarification/approval in RC
4.（未填寫完整）

</details>

**測試重點**：延續性問題 — 依賴 Q4 同一列的「Actions in Hibiscus 2」欄位

---

### Q6
**問題**：Sub-Type 為 "DDR" 的項目有幾筆？分別是什麼問題？

<details>
<summary>▶ 答案</summary>

2 筆：
- #8 Reboot issue（high speed signal noise）
- #9 Shmoo test（No definition for sample size & test criteria）

</details>

**測試重點**：篩選 + 列舉（Sub-Type 欄）

---

### Q7
**問題**：我想知道這份檔案整體的重點摘要。
**測試重點**：mode=full_summary（多筆檢核清單型資料的摘要）

---

### Q8
**問題**：摘要中提到 Type 為 "ME" 的項目最多，它們大致是什麼類型的問題？

<details>
<summary>▶ 答案</summary>

ME（機構）相關項目包括：CMF design（Logo 顏色）、Engrave（刻印錯誤）、Parting line（分模線品質）、Lens（鏡頭脫落，膠水問題）— 多與外觀設計、模具、組裝精度相關。

</details>

**測試重點**：延續性問題 — 摘要中的分組彙整（Type 欄分布趨勢）

---

### Q9
**問題**：這份檔案除了「Hibiscus 2」這個 Sheet 之外，還有其他 Sheet 嗎？裡面記錄的是什麼？

<details>
<summary>▶ 答案</summary>

有，「Sheet1」與「Raw data」。「Raw data」結構與「Hibiscus 2」相同（同樣的 Lessons Learned checklist），但最後一欄是「Actions in Nicosia」（記錄在 Nicosia 專案中採取的對應行動）。

</details>

**測試重點**：多 Sheet 探索（Raw data / Sheet1）

---

### Q10
**問題**："Raw data" 裡第2筆（Microphone）的 Actions in Nicosia，跟剛剛 Hibiscus 2 Sheet 裡同一筆的 Actions 有什麼不同？

<details>
<summary>▶ 答案</summary>

- Hibiscus 2 的 Actions：1. add in RFQ --> done, RFQ（Audio test result should be better than -50 dB SNR）；2. de-risk in A sample(Ajit) audio report THD < 5%?；3. keep the same microphone component in RFQ --> done
- Raw data 的 Actions in Nicosia：1. add in RFQ #046 [Chris] --> done, RFQ H.030（同樣 -50 dB SNR 標準）；2. THD < 5% [Chris] --> done, RFQ H.030；3. add "SPK0838HT4H-1" as key component [Chris] --> done

差異重點：Nicosia 版本標註了負責人 [Chris] 與更具體的 RFQ 編號（H.030），並多了「指定零件型號」的行動項目。

</details>

**測試重點**：長距離上下文 + 跨 Sheet 比較（同一議題在兩個專案中的處理方式）

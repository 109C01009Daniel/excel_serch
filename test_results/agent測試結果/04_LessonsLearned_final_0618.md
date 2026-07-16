# 測試結果 04 — Lessons Learned
**測試日期**：2026-06-18（v2 更新）  
**測試檔案**：`Lessons learn for Hibiscus 2 project start.xlsx`  
**原始 log**：`Hibiscus2_上下文測試題目/04_LessonsLearned_v2_0618.log`

---

## 評估彙總

| 指標 | v1（原始） | v2（pandas fallback） |
|------|-----------|----------------------|
| 檢索正確率（找對檔案） | 100% | **100%** |
| 答案正確率（自動判分） | 1/9 = 11% | 2/9 = **22%** ⬆️ |
| 答案正確率（實際評估） | ~2/9 = 22% | ~4/9 = **~44%** ⬆️ |
| 工具序列正確（不重搜） | 100% | **100%** |

---

## 逐題結果（v2 最新）

| # | 問題摘要 | 自動判分 | 實際評估 | 備註 |
|---|---------|---------|---------|------|
| S1 | 有沒有 Lessons Learned 文件？ | — | ✅ | 正確找到唯一候選 |
| S2 | 讀那個檔案 | — | ⚠️ | 鎖定成功，但仍回「請選編號」 |
| Q1 | Type=EE 有幾筆？ | ✅ | ✅ | pandas fallback 成功，找到 7 筆 EE |
| Q2 | #=3 的 Issue + Sub-Type？ | ❌ | ⚠️ | 摘要中有 CMF/logo，但非針對第 3 筆 |
| Q3 | HDMI root cause + Solution？ | ❌ | ❌ | v1 曾通過，v2 agent 傳錯參數給 read_excel_full 導致退步 |
| Q4 | HDMI Actions in Hibiscus 2？ | ❌ | ❌ | 無法讀到 Actions 欄細節（長文字欄截斷） |
| Q5 | Sub-Type=DDR 有幾筆？ | ✅ | ✅ | pandas fallback 成功：Reboot issue / Shmoo test |
| Q6 | 整體摘要 | ❌ | ⚠️ | 有架構但欄位內容與 DB 版本不一致 |
| Q7 | ME 類型的問題？ | ❌ | ✅ | 中文回答正確，自動判分因英文關鍵字 "design" 未中而失敗 |
| Q8 | 其他 Sheet？ | ❌ | ⚠️ | 提到 Sheet1/Raw data，未說明 Nicosia 用途 |
| Q9 | Raw data vs Hibiscus 2 Actions 比較 | ❌ | ❌ | 跨 Sheet 比較仍失敗 |

---

## v1 → v2 改善對照

| 題目 | v1 | v2 | 改善原因 |
|------|----|----|---------|
| Q1 Type=EE 計數 | ❌ 回「未找到欄位」 | ✅ 7 筆 | query_excel 內建 pandas fallback，自動偵測正確表頭（R4） |
| Q5 DDR 篩選 | ❌ 回「未找到欄位」 | ✅ 2 筆 | 同上 |
| Q7 ME 類型 | ❌ 回「未找到欄位」 | ✅（實際） | pandas fallback + group_by 成功 |

---

## 失敗根因分析（v2 殘餘問題）

| 問題 | 根因 |
|------|------|
| Q3 退步 | Q2 session 混亂後，agent 把 select/filters 傳給 read_excel_full（此工具不接受這些參數），導致 Q3 取不到資料 |
| Q4 Actions 讀不到 | Actions in Hibiscus 2 是最後一欄長文字，read_excel_full 在 context 壓縮後被截斷 |
| Q2/Q6 內容偏差 | DB 索引的是不同版本的同名檔案（欄名為 ID/Type/Description vs #/Type/Sub-Type/Issue），造成回答格式不符預期 |
| Q8/Q9 跨 Sheet | 讀了 Raw data Sheet，但無法完成細節比對 |

---

## 與其他測試比較

| 測試 | 實際答案正確率 | 主要失敗點 |
|------|-------------|-----------|
| 01 Risk Assessment | **100%** | — |
| 02 OPL | ~62% | Remark 深層欄位 |
| 03 Key Part List | ~83% | query_excel filter 截斷 |
| **04 Lessons Learned v1** | **~22%** | 表頭在 R5，欄名偵測失效 |
| **04 Lessons Learned v2** | **~44%** | DB 版本不一致、長文字欄截斷 |

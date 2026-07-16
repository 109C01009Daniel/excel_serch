# 測試結果 05 — Sample Allocation
**測試日期**：2026-06-18（v2 更新）  
**測試檔案**：`Sample alloaction-Hibiscus 2.xlsx`  
**原始 log**：`Hibiscus2_上下文測試題目/05_SampleAllocation_v2_0618.log`

---

## 評估彙總

| 指標 | v1（原始） | v2（pandas fallback） |
|------|-----------|----------------------|
| 檢索正確率（找對檔案） | 100% | **100%** |
| 答案正確率（自動判分） | 3/9 = 33% | 6/9 = **67%** ⬆️ |
| 答案正確率（實際評估） | ~3/9 = 33% | ~6/9 = **~67%** ⬆️ |
| 工具序列正確（不重搜） | 100% | **100%** |

---

## 逐題結果（v2 最新）

| # | 問題摘要 | 自動判分 | 實際評估 | 備註 |
|---|---------|---------|---------|------|
| S1 | 有沒有 Sample Allocation 文件？ | — | ✅ | 找到 3 個候選，含目標 |
| S2 | 讀那個 Sample Allocation 的檔案 | — | ⚠️ | 鎖定成功，但仍回「請選編號」 |
| Q1 | Summary 裡有哪幾種 sample 類型？ | ❌ | ⚠️ | 列出 C1/C2/D sample，仍漏 A sample |
| Q2 | CTN #1 的 Description？ | ✅ | ✅ | Fixed dome 12MP 360º，正確 |
| Q3 | NUE (PCBA) 負責人是誰？ | ❌ | ❌ | 回 "JH"（v1 回「未找到」，進步但仍錯）|
| Q4 | 同人負責 CTN #2 NUE？ | ❌ | ❌ | Q3 cascaded 失敗 |
| Q5 | ShippingAddresses Taipei 聯絡人？ | ✅ | ✅ | Arial Chen，正確 |
| Q6 | 整體摘要 | ❌ | ✅ | 正確識別是樣品分配文件，含 5 個 Sheet 說明 |
| Q7 | Taipei 完整地址？ | ✅ | ✅ | Keenfinity Co., Ltd, 4F, Jianguo North Road，正確 |
| Q8 | CTN Sheet 說明？ | ❌ | ✅ | 不再幻覺，正確描述 CTN 編號內容 |
| Q9 | A sample vs D sample 哪個多？ | ❌ | ✅ | A sample 比 D sample 多（正確方向） |

---

## v1 → v2 改善對照

| 題目 | v1 | v2 | 改善原因 |
|------|----|----|---------|
| Q6 整體摘要 | ❌ 只讀 ShippingAddresses | ✅ 完整多 Sheet 概述 | session 路由改善，讀到完整 Sheet 清單 |
| Q8 CTN Sheet 說明 | ❌ 幻覺成「Hibot 風險評估」 | ✅ 正確描述 CTN 內容 | 不再誤判資料語意 |
| Q9 A vs D 比較 | ❌ 輸出 PCBA 數量而非 A/D | ✅ 正確比較 A vs D | pandas fallback 協助查詢 |

---

## 失敗根因分析（v2 殘餘問題）

| 問題 | 根因 |
|------|------|
| Q1 A sample 缺漏 | Summary Sheet 有合併儲存格的多層表頭，query_excel 偵測 group_by='C1 sample' 而非列舉所有 sample 類型，A sample 欄位未被掃到 |
| Q3/Q4 NUE 負責人錯誤 | Sample Allocation Sheet 是兩層表頭（R3=測試團隊名稱、R4=負責人姓名）；pandas fallback 偵測表頭選了 R3，R4 的人名（Sting/Andreas）掉入資料列，且 DB 版本的人名可能不同（顯示 JH） |

---

## 與其他測試比較

| 測試 | 實際答案正確率 | 主要失敗點 |
|------|-------------|-----------|
| 01 Risk Assessment | **100%** | — |
| 02 OPL | ~62% | Remark 深層欄位 |
| 03 Key Part List | ~83% | query_excel filter 截斷 |
| 04 Lessons Learned v2 | ~44% | DB 版本不一致、長文字截斷 |
| **05 Sample Allocation v1** | **~33%** | 多層合併表頭 + session 鎖定 + 幻覺 |
| **05 Sample Allocation v2** | **~67%** | 多層表頭（Q3/Q4）、A sample 缺漏（Q1） |

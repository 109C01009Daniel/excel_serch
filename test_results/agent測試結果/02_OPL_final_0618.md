# 測試結果 02 — OPL（Open Point List）
**測試日期**：2026-06-18  
**測試檔案**：`Hibiscus 2_OPL.xlsx`（21 個 Sheet）  
**原始 log**：`Hibiscus2_上下文測試題目/02_OPL_RETEST_0618.log`

---

## 評估彙總

| 指標 | 結果 |
|------|------|
| 檢索正確率（找對檔案） | S1+S2 = **100%** |
| 答案正確率（可判分題） | ~5/8 = **~62%** |
| 工具序列正確（追問未重搜） | 8/8 = **100%** |

---

## 逐題結果

| # | 題型 | 問題摘要 | 鎖定 | 答案 | 備註 |
|---|------|---------|------|------|------|
| S1 | 檔案探索 | OPL 檔案在哪裡？ | ✅ | —（不判） | 正確用 search_filename（0612 版此步驟工具誤路由，現已修復）|
| S2 | 鎖定脈絡 | 第1個，列出 Sheet | ✅ | —（不判） | 成功鎖定，回傳 10 個 Sheet 名稱 |
| Q1 | 特定欄位查找 | Team List 的 R&D Sponsor 是誰？ | ✅ | ✅ | Sun Marty, Taipei |
| Q2 | 延續性查找 | （CPT）裡的 PM 是誰？ | ✅ | ✅ | Derkx Bart, Eindhoven |
| Q3 | 計數+列舉 | Open 項目幾項？主題是什麼？ | ✅ | ⚠️ | 答 25 項（0612 版答 30 項），數字不一致，需人工確認哪個正確 |
| Q4 | 特定列查找 | Lens selection 負責人與狀態？ | ✅ | ✅ | Bart Eunice, Closed |
| Q5 | 延續性+深層欄位 | Lens selection 最後決定哪款？ | ✅ | ❌ | 答了 Chicony/Primax 等模組供應商（錯），正確答案是 Remark 欄的 Evetar E3746 |
| Q6 | 整體摘要 | 這份 OPL 的整體重點摘要 | ✅ | ⚠️ | 只摘要 OPL_Camera Sheet，未涵蓋 Team List、project log 等其他重要 Sheet |
| Q7 | 代名詞延續+新 Sheet | 它裡面有沒有 Cost/Budget 相關 Sheet？ | ✅ | ✅ | 正確找到 Cost Driver Sheet，內容摘要合理 |
| Q8 | 長距離上下文回溯 | 回到一開始的 Team List，Business Sponsor 是誰？ | ✅ | ✅ | Rybakov Dmitry, Eindhoven |

---

## 相較 0612 版本的改善

| 項目 | 0612 | 0618 |
|------|------|------|
| S1 工具誤路由（read_file file_path='search_filename'） | ❌ 失敗 | ✅ 修復 |
| 候選選擇「第1個」 | 未測試 | ✅ 正常運作 |
| Q7 Cost Sheet | 未跑 | ✅ 通過 |
| Q8 長距離回溯 | 未跑 | ✅ 通過 |
| Q5 Lens 最後決定 | ❌ 找不到 | ❌ 仍錯（答案內容不同但仍錯）|

---

## 失敗根因分析

| 問題 | 根因 |
|------|------|
| Q3 Open 數量不一致（25 vs 30） | query_excel 跨不同版本的計算結果不穩定，可能與 OPL_Camera Sheet 的空白列或資料範圍判斷有關 |
| Q5 Lens 決定答錯 | Remark 欄為長文字備註，read_excel_full 讀取時受 context 限制，LLM 抓到了不相關的相機模組供應商資料 |
| Q6 摘要只讀一個 Sheet | 全檔摘要請求觸發 Sheet Map 後，LLM 只選了 OPL_Camera 做深讀，未主動掃描其他重要 Sheet |

---

## 強項 / 弱點總結

**強項**
- 檔案搜尋與鎖定：100%
- 不重複搜尋（工具序列）：100%
- 直接人名/狀態/角色查找：穩定
- 長距離上下文回溯（Q8）：通過

**弱點**
- Remark 欄等長文字深層備註：難以精確定位
- 多 Sheet 全檔摘要：只讀主要 Sheet，遺漏其他
- 計數結果在不同執行間偶有不一致

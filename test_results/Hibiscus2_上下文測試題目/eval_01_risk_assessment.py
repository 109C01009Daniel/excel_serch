"""
評估腳本 — 測試題目 01 Risk Assessment（自動判分版）

跟舊版 run_*_retest.py 的差別：
  舊版：把問題餵給 agent → 印出回答 →（人腦判對錯）
  本版：問題 + 標準答案 + 期望檔案 → run() → 自動比對 → ✅/❌ → 最後算準確率

判分維度（對應論文要呈現的能力）：
  1. 檢索正確率 retrieval —— 有沒有從 500+ 文件中找到「正確的那一份」
  2. 答案正確率 answer   —— 回答是否包含標準答案的關鍵事實（關鍵字比對）
  3. 工具序列 tool_seq   —— 選定檔案後是否還在亂重新搜尋（reuse 檢查）

誠實聲明：關鍵字比對只適合「有明確答案值」的題目（人名、日期、數值）。
列舉題（Q5 列出多筆 ID）、彙整題（Q6）、開放摘要（Q7）關鍵字比對不可靠，
本腳本將這些標為 scoring="manual"，自動跑但不計入自動分數，另外列出供人工複核。
"""
import sys, os, json, re

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from agent.lc_agent import run, reset_session

SESSION_ID = "eval_01_risk_assessment"

# 這套題目的目標檔案（檢索正確 = sources/tool_calls 指向這個檔名）
TARGET_FILE = "Hibiscus 2_Risk Assessment.xlsx"

# ── 題庫（題目 + 標準答案，逐字對應 01_Risk_Assessment.md）────────────────
# 欄位說明：
#   scoring: "auto"          → 用 answer_all / answer_any 自動判答案對錯
#            "manual"        → 自動跑、但答案需人工複核（列舉/彙整/摘要題）
#            "retrieval_only"→ 探索題，只看有沒有找到檔案，不判答案
#            "setup"         → 使用者指定檔案的回合，只為維持 session 上下文，完全不計分
#   answer_all : 這些關鍵字「全部」要出現在回答中才算答對
#   answer_any : 這些關鍵字「至少一個」要出現（用於同義/多種寫法）
#   reuse_file : True 表示此題在檔案已知後追問，理想上不該再 search_filename
TEST_CASES = [
    {
        "id": "Q1", "category": "檔案探索",
        "question": "Hibiscus2 專案有沒有風險評估（Risk Assessment）相關的文件？",
        "scoring": "retrieval_only",
        "answer_all": [], "answer_any": [],
        "reuse_file": False,
    },
    {
        # Q1 找到 2 個候選（Risk Assessment + Penguin），使用者在此鎖定正確檔案。
        # 用「第1個」而非貼路徑，順便驗證 resolve_context 的候選選擇解析。
        "id": "SEL", "category": "使用者指定檔案（鎖定脈絡）",
        "question": "第1個",
        "scoring": "setup",
        "answer_all": [], "answer_any": [],
        "reuse_file": False,
    },
    {
        "id": "Q2", "category": "metadata讀取",
        "question": "這份 Risk Assessment 的 PjM（專案經理）是誰？最後更新日期是什麼時候？",
        "scoring": "auto",
        "answer_all": ["Eunice Hsiao", "2025-12-09"], "answer_any": [],
        "reuse_file": True,
    },
    {
        "id": "Q3", "category": "計數規則",
        "question": "目前 Open 的風險或機會總共有幾筆？Closed 的有幾筆？",
        "scoring": "auto",
        # 標準答案 Open:12 / Closed:0。關鍵在「12」這個正確計數（不可被命中列數誤導）
        "answer_all": ["12"], "answer_any": ["closed", "關閉", "0 筆"],
        "reuse_file": True,
    },
    {
        "id": "Q4", "category": "跨列比較找最大值",
        "question": "Risk Index（風險指數）最高的是哪一筆？問題內容是什麼？",
        "scoring": "auto",
        "answer_all": ["16"], "answer_any": ["thermal", "rick", "id 8"],
        "reuse_file": True,
    },
    {
        "id": "Q5", "category": "多筆彙整列舉",
        "question": "Rick 是哪幾筆風險的 Owner？這些風險的 Category 分別是什麼？",
        # 標準答案：ID 2/3/7/8/9/11 + 各自 Category。列舉題關鍵字比對不可靠 → 人工複核
        "scoring": "manual",
        "answer_all": [], "answer_any": ["2", "3", "7", "8", "9", "11"],
        "reuse_file": True,
    },
    {
        "id": "Q6", "category": "延續性彙整",
        "question": "針對剛剛 Rick 負責的這幾筆，Response Strategy 大多是 Mitigate 還是 Avoid？",
        "scoring": "manual",
        "answer_all": [], "answer_any": ["mitigate"],
        "reuse_file": True,
    },
    {
        "id": "Q7", "category": "整體摘要 full_summary",
        "question": "我想要這份檔案的整體摘要，重點講給我聽。",
        "scoring": "manual",
        "answer_all": [], "answer_any": ["risk", "風險"],
        "reuse_file": True,
    },
    {
        "id": "Q8", "category": "延續性+回讀特定列",
        "question": "摘要裡提到 Risk Index 最高的那筆，它的 Response Plan 詳細寫了什麼？",
        "scoring": "auto",
        "answer_all": [], "answer_any": ["alternative proposal", "123mm", "thermal simulation"],
        "reuse_file": True,
    },
    {
        "id": "Q9", "category": "篩選特定欄位值",
        "question": "這份風險評估表裡，有沒有任何屬於「Opportunity」（機會）而不是「Risk」（風險）的項目？是哪一筆？",
        "scoring": "auto",
        # 正確答案是「有，ID 2（Digital rotate）」；接受多種寫法（「有一筆」「ID 是 2」「digital rotate」）
        "answer_all": ["Opportunity"],
        "answer_any": ["有一筆", "有 1 筆", "id 是 2", "id=2", "id2", "編號 2", "digital rotate"],
        "reuse_file": True,
    },
    {
        "id": "Q10", "category": "代名詞延續+冷門metadata",
        "question": "那這份檔案的 Contingency Budget 是多少？",
        "scoring": "auto",
        # 正確答案就是 0；簡潔答「0」也算對，不強制答案要重複出現「Contingency」字樣
        "answer_all": [], "answer_any": ["是 0", "為 0", "：0", "budget 0", "0"],
        "reuse_file": True,
    },
]

SEARCH_TOOLS = {"search_filename", "search_content", "list_files"}


# ── 判分函式 ──────────────────────────────────────────────────────────
def _norm(s: str) -> str:
    """正規化：轉小寫、去空白，讓 'Eunice Hsiao' 能對上 'eunice  hsiao'"""
    return re.sub(r"\s+", "", (s or "").lower())


def check_answer(content: str, case: dict):
    """回傳 (passed: bool|None, detail: str)。None = 不判（探索題）"""
    if case["scoring"] == "retrieval_only":
        return None, "探索題，不判答案"
    if case["scoring"] == "setup":
        return None, "鎖定檔案回合，不計分"

    c = _norm(content)
    all_kw = case.get("answer_all", [])
    any_kw = case.get("answer_any", [])

    missing_all = [k for k in all_kw if _norm(k) not in c]
    hit_any = [k for k in any_kw if _norm(k) in c]

    all_ok = len(missing_all) == 0
    any_ok = (not any_kw) or len(hit_any) > 0
    passed = all_ok and any_ok

    parts = []
    if all_kw:
        parts.append(f"必含{all_kw}→{'缺:'+str(missing_all) if missing_all else 'OK'}")
    if any_kw:
        parts.append(f"任一{any_kw}→命中{hit_any if hit_any else '無'}")
    return passed, "; ".join(parts)


def check_retrieval(result: dict) -> bool:
    """檢索正確：回答/來源指到目標檔名，或「在已鎖定檔案上用內容工具作答且未改搜其他檔」。
    後者修正假陰性：query_excel 回答精簡、不回放檔名，但確實在正確檔案上運算。"""
    blob = _norm(json.dumps(result.get("sources", []), ensure_ascii=False))
    blob += _norm(json.dumps(result.get("tool_calls", []), ensure_ascii=False))
    blob += _norm(result.get("content", ""))
    if _norm(TARGET_FILE) in blob:
        return True
    actions = [t.get("action") for t in result.get("tool_calls", [])]
    used_content_tool = any(a in ("read_file", "read_excel_full", "query_excel") for a in actions)
    re_searched = any(a == "search_filename" for a in actions)
    return used_content_tool and not re_searched


def check_tool_seq(result: dict, case: dict):
    """工具序列檢查：檔案已知的追問題，理想上不該再 search_filename。
    回傳 (ok: bool|None, actions: list)。None = 此題本來就該搜尋（探索題）"""
    actions = [t.get("action") for t in result.get("tool_calls", [])]
    if not case.get("reuse_file"):
        return None, actions   # 探索題本來就要搜尋
    re_searched = any(a == "search_filename" for a in actions)
    return (not re_searched), actions


# ── 主流程 ────────────────────────────────────────────────────────────
def main():
    reset_session(SESSION_ID)
    rows = []

    for case in TEST_CASES:
        result = run(SESSION_ID, case["question"])
        content = result.get("content", "")

        ans_pass, ans_detail = check_answer(content, case)
        ret_pass = check_retrieval(result)
        tool_ok, actions = check_tool_seq(result, case)

        rows.append({
            "id": case["id"], "category": case["category"], "scoring": case["scoring"],
            "ans_pass": ans_pass, "ans_detail": ans_detail,
            "ret_pass": ret_pass, "tool_ok": tool_ok, "actions": actions,
            "content": content,
        })

        # 逐題輸出
        print(f"\n{'='*72}")
        print(f"{case['id']} [{case['category']}] scoring={case['scoring']}")
        print(f"Q: {case['question']}")
        print('-'*72)
        print(f"A: {content[:400]}{'...' if len(content) > 400 else ''}")
        print('-'*72)
        ans_mark = {True: "✅對", False: "❌錯", None: "—（不判）"}[ans_pass]
        ret_mark = "✅找到" if ret_pass else "❌沒找到正確檔案"
        if tool_ok is None:
            tool_mark = f"—（探索題，工具={actions}）"
        else:
            tool_mark = ("✅未重搜" if tool_ok else "⚠️重新搜尋了") + f"（工具={actions}）"
        print(f"  檢索正確：{ret_mark}")
        print(f"  答案正確：{ans_mark}   [{ans_detail}]")
        print(f"  工具序列：{tool_mark}")
        sys.stdout.flush()

    # ── 彙總準確率表 ──────────────────────────────────────────────────
    scored = [r for r in rows if r["scoring"] != "setup"]   # setup 回合不計分
    auto_cases = [r for r in scored if r["scoring"] == "auto"]
    manual_cases = [r for r in scored if r["scoring"] == "manual"]
    ret_cases = scored  # 所有實題都該找到檔案（不含 setup）
    reuse_cases = [r for r in scored if r["tool_ok"] is not None]

    def pct(n, d): return f"{n}/{d} = {100*n/d:.0f}%" if d else "—"

    ret_ok = sum(1 for r in ret_cases if r["ret_pass"])
    ans_ok = sum(1 for r in auto_cases if r["ans_pass"])
    tool_ok_n = sum(1 for r in reuse_cases if r["tool_ok"])

    print(f"\n\n{'#'*72}")
    print("# 評估彙總 — 01 Risk Assessment")
    print('#'*72)
    print(f"\n計分題數：{len(scored)}（自動判分 {len(auto_cases)} 題、人工複核 {len(manual_cases)} 題；另有鎖定檔案回合不計分）\n")
    print(f"  檢索正確率（找對檔案）   ：{pct(ret_ok, len(ret_cases))}")
    print(f"  答案正確率（僅自動判分題）：{pct(ans_ok, len(auto_cases))}")
    print(f"  工具序列正確（追問未重搜）：{pct(tool_ok_n, len(reuse_cases))}")

    auto_fail = [r['id'] for r in auto_cases if not r['ans_pass']]
    if auto_fail:
        print(f"\n  ❌ 答案判錯：{auto_fail}")
    print(f"\n  ⚠️ 需人工複核（列舉/彙整/摘要題）：{[r['id'] for r in manual_cases]}")
    for r in manual_cases:
        print(f"      - {r['id']} {r['category']}：{r['content'][:80]}...")


if __name__ == "__main__":
    main()

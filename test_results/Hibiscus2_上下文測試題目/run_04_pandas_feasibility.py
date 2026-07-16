"""
可行性測試：pandas 工具能否解決 04 Lessons Learned 的表頭偵測失敗問題
測試 Q1/Q3/Q5/Q7 — 這四題在原測試全部失敗（query_excel 回「未找到欄位」）
"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent.lc_agent import run, reset_session, _session_context

SESSION_ID = "test_04_pandas_feasibility"
TARGET_FILE = "Lessons learn for Hibiscus 2 project start.xlsx"

TURNS = [
    {
        "id": "S1",
        "q": "Hibiscus2 有沒有「經驗教訓」（Lessons Learned）相關的文件？",
        "note": "找檔案",
    },
    {
        "id": "S2",
        "q": "就是那個 Lessons learn for Hibiscus 2 的檔案，幫我讀一下",
        "note": "鎖定檔案",
    },
    {
        "id": "Q1",
        "q": "這份檔案裡，Type 是 EE 的項目有幾筆？",
        "note": "原測試失敗：query_excel 找不到 Type 欄",
        "keywords": ["3", "EE"],
    },
    {
        "id": "Q3",
        "q": "關於 HDMI Certificate 這個議題，root cause 跟建議的 Solution 分別是什麼？",
        "note": "原測試通過，驗證不退步",
        "keywords": ["No clear requirement", "CRS"],
    },
    {
        "id": "Q5",
        "q": "Sub-Type 為 DDR 的項目有幾筆？分別是什麼問題？",
        "note": "原測試失敗：query_excel 找不到 Sub-Type 欄",
        "keywords": ["2", "DDR"],
    },
    {
        "id": "Q7",
        "q": "摘要中提到 Type 為 ME 的項目最多，它們大致是什麼類型的問題？",
        "note": "原測試失敗：query_excel 找不到 Type 欄",
        "keywords": ["ME"],
    },
]


def _ctx():
    return _session_context.get(SESSION_ID, {})


reset_session(SESSION_ID)

for turn in TURNS:
    result = run(SESSION_ID, turn["q"])
    ctx = _ctx()
    keywords = turn.get("keywords")
    if keywords:
        content_lower = result["content"].lower()
        passed = all(kw.lower() in content_lower for kw in keywords)
        status = "✅ PASS" if passed else "❌ FAIL"
    else:
        status = "—"

    print(f"\n{'='*70}")
    print(f"{turn['id']}: {turn['q']}")
    print(f"NOTE: {turn['note']}")
    print(f"{'='*70}")
    print(f"[answer] {status}  keywords={keywords}")
    print(f"[tools]  {[(t.get('action'), list(t.get('args', {}).keys())) for t in result['tool_calls']]}")
    print(f"[content]\n{result['content'][:600]}")
    sys.stdout.flush()

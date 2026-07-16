import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent.lc_agent import run, reset_session, _session_context

SESSION_ID = "test_04_lessons_learned"
TARGET_FILE = "Lessons learn for Hibiscus 2 project start.xlsx"
SEARCH_TOOLS = {"search_filename", "search_content", "list_files"}

SETUP_TURNS = [
    {
        "id": "S1",
        "question": "Hibiscus2 有沒有「經驗教訓」（Lessons Learned）相關的文件？",
        "note": "探索候選檔案，不計分",
        "expect_locked": False,
    },
    {
        "id": "S2",
        "question": "就是那個 Lessons learn for Hibiscus 2 的檔案，幫我讀一下",
        "note": "使用者明確選檔，必須鎖定目標",
        "expect_locked": True,
    },
]

QUESTIONS = [
    "這份檔案裡，Type 是 EE 的項目有幾筆？",
    "第3筆（# = 3）的 Issue 是什麼？對應的 Sub-Type 是什麼？",
    "關於 HDMI Certificate 這個議題，root cause 跟建議的 Solution 分別是什麼？",
    "針對這個 HDMI 議題，在 Hibiscus 2 專案裡實際採取了什麼 Actions？",
    "Sub-Type 為 DDR 的項目有幾筆？分別是什麼問題？",
    "我想知道這份檔案整體的重點摘要。",
    "摘要中提到 Type 為 ME 的項目最多，它們大致是什麼類型的問題？",
    "這份檔案除了「Hibiscus 2」這個 Sheet 之外，還有其他 Sheet 嗎？裡面記錄的是什麼？",
    "Raw data 裡第2筆（Microphone）的 Actions in Nicosia，跟剛剛 Hibiscus 2 Sheet 裡同一筆的 Actions 有什麼不同？",
]

ANSWERS = [
    ["3", "EE"],
    ["CMF", "Wrong colour", "Bosch logo"],
    ["No clear requirement", "CRS", "Solution"],
    ["HDMI", "RFQ", "covered", "budget"],
    ["2", "DDR", "Reboot", "Shmoo"],
    ["Lessons", "Sheet", "Type"],
    ["ME", "CMF", "design", "logo"],
    ["Raw data", "Sheet1", "Nicosia"],
    ["Nicosia", "RFQ", "Chris"],
]


def _ctx():
    return _session_context.get(SESSION_ID, {})


def _is_locked_to_target():
    ctx = _ctx()
    name = ctx.get("last_file_name") or ""
    path = ctx.get("last_file_path") or ""
    return TARGET_FILE in name or TARGET_FILE in path


def _result_mentions_target(result):
    blob = json.dumps(result.get("sources", []), ensure_ascii=False)
    blob += json.dumps(result.get("tool_calls", []), ensure_ascii=False)
    blob += result.get("content", "")
    return TARGET_FILE in blob


def _uses_file_search(result):
    return any(t.get("action") in SEARCH_TOOLS for t in result.get("tool_calls", []))


def _check_answer(content, keywords):
    lower = content.lower()
    return all(kw.lower() in lower for kw in keywords)


def _print_turn(label, question, result, expect_locked=True, note="",
                allow_search=False, answer_keywords=None):
    ctx = _ctx()
    locked = _is_locked_to_target()
    mentions_target = _result_mentions_target(result)
    used_search = _uses_file_search(result)
    lock_ok = ((locked or mentions_target) and (allow_search or not used_search)) if expect_locked else True

    answer_ok = None
    if answer_keywords:
        answer_ok = _check_answer(result.get("content", ""), answer_keywords)

    print(f"\n{'='*70}")
    print(f"{label}: {question}")
    if note:
        print(f"NOTE: {note}")
    print('='*70)
    print(f"\n[type] {result['type']}")
    print(f"[lock] {'PASS' if lock_ok else 'FAIL'}")
    if answer_ok is not None:
        print(f"[answer] {'✅ PASS' if answer_ok else '❌ FAIL'}  (keywords={answer_keywords})")
    print(f"[used_file_search] {used_search}")
    print(f"[ctx.last_file_name] {ctx.get('last_file_name')}")
    print(f"[content]\n{result['content']}")
    print(f"\n[sources] {result['sources']}")
    print(f"[tool_calls] {[(t.get('action'), t.get('args')) for t in result['tool_calls']]}")
    sys.stdout.flush()


reset_session(SESSION_ID)

for turn in SETUP_TURNS:
    result = run(SESSION_ID, turn["question"])
    _print_turn(
        turn["id"],
        turn["question"],
        result,
        expect_locked=turn["expect_locked"],
        note=turn["note"],
        allow_search=not turn["expect_locked"],
    )

if not _is_locked_to_target():
    print(f"\n[ABORT] setup 後沒有鎖定到 {TARGET_FILE}，後續題目不跑。")
    print(f"[context] {_ctx()}")
    sys.exit(1)

for i, (q, ans) in enumerate(zip(QUESTIONS, ANSWERS), 1):
    result = run(SESSION_ID, q)
    _print_turn(f"Q{i}", q, result, expect_locked=True, answer_keywords=ans)

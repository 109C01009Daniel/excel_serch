import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent.lc_agent import run, reset_session, _session_context

SESSION_ID = "test_02_opl_context_lock"
TARGET_FILE = "Hibiscus 2_OPL.xlsx"
SEARCH_TOOLS = {"search_filename", "search_content", "list_files"}

SETUP_TURNS = [
    {
        "id": "S1",
        "question": "Hibiscus2 的 OPL（Open Point List）檔案在哪裡？",
        "note": "探索候選檔案，不計分",
        "expect_locked": False,
    },
    {
        "id": "S2",
        "question": "第1個，就是 Hibiscus 2_OPL.xlsx，先幫我列出這份檔案有哪些 Sheet",
        "note": "使用者明確選檔，必須鎖定 Hibiscus 2_OPL.xlsx",
        "expect_locked": True,
    },
]

QUESTIONS = [
    "Team List 裡，R&D Sponsor 是誰？他在哪個地點？",
    "（CPT）裡的 PM是誰？",
    "目前狀態是 Open 的項目有幾項？分別是什麼主題？",
    "Lens selection這個項目的負責人是誰？目前狀態是什麼？",
    "剛剛提到的 Lens selection，最後決定用哪一款 Lens？",
    "我想看一下這份 OPL 檔案的整體重點摘要。",
    "它裡面有沒有跟 Cost 或 Budget 相關的 Sheet？內容大概是什麼？",
    "回到一開始問的 Team List，Business Sponsor 是誰？",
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


def _print_turn(label, question, result, expect_locked=True, note="", allow_search=False):
    ctx = _ctx()
    locked = _is_locked_to_target()
    mentions_target = _result_mentions_target(result)
    used_search = _uses_file_search(result)
    lock_ok = ((locked or mentions_target) and (allow_search or not used_search)) if expect_locked else True

    print(f"\n{'='*70}")
    print(f"{label}: {question}")
    if note:
        print(f"NOTE: {note}")
    print('='*70)
    print(f"\n[type] {result['type']}")
    print(f"[lock] {'PASS' if lock_ok else 'FAIL'}")
    print(f"[used_file_search] {used_search}")
    print(f"[ctx.last_file_name] {ctx.get('last_file_name')}")
    print(f"[ctx.last_file_path] {ctx.get('last_file_path')}")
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

for i, q in enumerate(QUESTIONS, 1):
    result = run(SESSION_ID, q)
    _print_turn(f"Q{i}", q, result, expect_locked=True)

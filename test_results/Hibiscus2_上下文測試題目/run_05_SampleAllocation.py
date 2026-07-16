import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent.lc_agent import run, reset_session, _session_context

SESSION_ID = "test_05_sample_allocation"
TARGET_FILE = "Sample alloaction-Hibiscus 2.xlsx"
SEARCH_TOOLS = {"search_filename", "search_content", "list_files"}

SETUP_TURNS = [
    {
        "id": "S1",
        "question": "Hibiscus2 有沒有樣品分配（Sample Allocation）相關的文件？",
        "note": "探索候選檔案，不計分",
        "expect_locked": False,
    },
    {
        "id": "S2",
        "question": "就是那個 Sample Allocation 的檔案，幫我讀一下",
        "note": "使用者明確選檔，必須鎖定目標",
        "expect_locked": True,
    },
]

QUESTIONS = [
    "這份檔案的 Summary 裡，列出了哪幾種 sample 類型（例如 A / C1 / C2 / D）？",
    "CTN #1（NDS-5804-F360）的 Description 是什麼？",
    "在 Sample Allocation 裡，CTN A（NDS-5804-F360）這組樣品，負責 NUE (PCBA) 測試的人是誰？",
    "剛剛提到的這個人，他是不是也負責其他 CTN（例如 #2 NDS-5804-F360LE）的 NUE 測試？",
    "ShippingAddresses 裡，Taipei 的聯絡人是誰？",
    "我想要這份檔案的整體摘要，主要在講什麼？",
    "摘要裡提到的 ShippingAddresses，剛剛問的 Taipei 聯絡人完整地址是什麼？",
    "這份檔案裡的 CTN 這個 Sheet，跟 Sample Allocation 裡用的 CTN 編號是同一套嗎？大概記錄什麼內容？",
    "整體來說，Hibiscus2 目前規劃的 A sample 跟 D sample 數量，哪一個比較多？",
]

ANSWERS = [
    ["A sample", "C1", "C2", "D sample"],
    ["Fixed dome", "12MP", "360"],
    ["Sting", "Andreas"],
    ["是", "Sting", "Andreas"],
    ["Arial", "Taipei"],
    ["Sample", "分配", "CTN", "Shipping"],
    ["Keenfinity", "Jianguo", "Taipei", "4F"],
    ["CTN", "Sheet"],
    ["A sample", "D sample"],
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

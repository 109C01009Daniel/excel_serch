import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agent.lc_agent import run, reset_session, _session_context

SESSION_ID = "test_03_key_part_list"
TARGET_FILE = "Hibiscus 2_key_part_list_20251008.xlsx"
SEARCH_TOOLS = {"search_filename", "search_content", "list_files"}

SETUP_TURNS = [
    {
        "id": "S1",
        "question": "Hibiscus2 專案有沒有關鍵零件清單（Key Part List / BOM）的文件？",
        "note": "探索候選檔案，不計分",
        "expect_locked": False,
    },
    {
        "id": "S2",
        "question": "就是那個 key_part_list 的檔案，幫我讀一下",
        "note": "使用者明確選檔，必須鎖定目標",
        "expect_locked": True,
    },
]

QUESTIONS = [
    "這份檔案裡總共列出幾項關鍵零件？",
    "Sensor 這項用的是哪個品牌、哪個型號？",
    "Lens 的型號目前是已經確定還是 TBD？",
    "哪些項目的 Brand 是 TI（Texas Instruments）？列出來。",
    "剛剛列出的這些 TI 零件裡，有哪幾個的 Note 標示為 Recommend 而不是 Specify？",
    "這份檔案的整體摘要是什麼？（用途、內容、重點）",
    "摘要中提到的 Gyro sensor，是哪個品牌、型號？",
    "這份檔案是哪一天更新的？",
    "跟剛剛的 Sensor 相比，EEPROM 用的是哪個品牌？",
]

ANSWERS = [
    ["15"],
    ["OV", "IMX676"],
    ["TBD"],
    ["Motor driver", "PWM Driver", "Ethernet PHY", "IR LED driver", "DRV8830", "LP5009", "DP83867", "TPS92200"],
    ["IR LED", "TPS92200", "Recommend"],
    ["key part", "zero件", "BOM", "sensor", "lens"],
    ["Bosch", "BMI270"],
    ["2025-10-08", "20251008"],
    ["ST", "M24128"],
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

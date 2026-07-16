"""
Layer 2 測試：透過 HTTP API 測完整 Agent 流程（需要 LLM，較慢）

執行：
  python tests/test_agent.py              # 所有 agent 測試
  python tests/test_agent.py --case CRS   # 只跑名稱含 CRS 的測試
  python tests/test_agent.py --single     # 只跑單輪測試
  python tests/test_agent.py --multi      # 只跑多輪對話測試
"""
import sys, os, json, time, uuid, argparse
import urllib.request, urllib.error

API_BASE = "http://127.0.0.1:8502/api"

GREEN  = "\033[92m"
RED    = "\033[91m"
YELLOW = "\033[93m"
CYAN   = "\033[96m"
GRAY   = "\033[90m"
RESET  = "\033[0m"
BOLD   = "\033[1m"

results = {"pass": 0, "fail": 0, "errors": []}


# ── HTTP 呼叫 ─────────────────────────────────────────────────────────────

def call_agent(session_id: str, question: str, timeout: int = 180) -> dict:
    """呼叫 /chat/stream，解析 SSE 事件，回傳單輪結果"""
    url = f"{API_BASE}/chat/stream"
    payload = json.dumps({"session_id": session_id, "message": question}).encode()
    req = urllib.request.Request(
        url, data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    tools_used = []
    final_event = {}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            buf = ""
            while True:
                chunk = resp.read(1024)
                if not chunk:
                    break
                buf += chunk.decode("utf-8", errors="replace")
                while "\n\n" in buf:
                    part, buf = buf.split("\n\n", 1)
                    part = part.strip()
                    if not part.startswith("data:"):
                        continue
                    try:
                        evt = json.loads(part[5:].strip())
                    except Exception:
                        continue
                    if evt.get("event") == "tool_done":
                        tools_used.append(evt.get("action", ""))
                    if evt.get("event") == "done":
                        final_event = evt
    except urllib.error.URLError as e:
        return {"error": str(e), "tools_used": tools_used}

    return {
        "type":       final_event.get("type", ""),
        "content":    final_event.get("content", ""),
        "tool_calls": final_event.get("tool_calls", []),
        "tools_used": tools_used
    }


# ── 斷言檢查 ──────────────────────────────────────────────────────────────

def check_turn(turn_result: dict, turn_expect: dict) -> list:
    """檢查單一輪次，回傳失敗原因清單（空表示通過）"""
    reasons = []
    resp_type  = turn_result.get("type", "")
    content    = turn_result.get("content", "")
    tools_used = turn_result.get("tools_used", [])

    if "error" in turn_result:
        reasons.append(f"HTTP 錯誤：{turn_result['error']}")
        return reasons

    et = turn_expect.get("expect_type")
    if et and resp_type != et:
        reasons.append(f"類型 '{resp_type}' ≠ 預期 '{et}'")

    for t in turn_expect.get("expect_tools_used", []):
        if t not in tools_used:
            reasons.append(f"未使用工具 '{t}'（實際：{tools_used}）")

    for t in turn_expect.get("expect_not_tools_used", []):
        if t in tools_used:
            reasons.append(f"不應使用工具 '{t}'")

    for kw in turn_expect.get("expect_in_answer", []):
        if kw.lower() not in content.lower():
            reasons.append(f"回答未含「{kw}」")

    for kw in turn_expect.get("expect_not_in_answer", []):
        if kw.lower() in content.lower():
            reasons.append(f"回答不應含「{kw}」")

    return reasons


def fmt_tools(tools: list) -> str:
    return f"{CYAN}" + (" → ".join(tools) if tools else "（無工具）") + RESET


def fmt_content(content: str) -> str:
    return content[:120].replace("\n", " ")


# ── 單輪測試 ──────────────────────────────────────────────────────────────

def run_single(case: dict):
    name       = case["name"]
    session_id = "test_" + uuid.uuid4().hex[:8]

    print(f"  {YELLOW}⏳{RESET}  {name}")
    t0     = time.time()
    result = call_agent(session_id, case["question"])
    elapsed = time.time() - t0
    print(f"\033[1A\033[2K", end="")

    reasons = check_turn(result, case)

    if not reasons:
        print(f"  {GREEN}✅ PASS{RESET}  {name}  {GRAY}({elapsed:.0f}s){RESET}")
        print(f"         工具：{fmt_tools(result.get('tools_used', []))}")
        print(f"         回應({result.get('type','')})：{fmt_content(result.get('content',''))}")
        results["pass"] += 1
    else:
        print(f"  {RED}❌ FAIL{RESET}  {name}  {GRAY}({elapsed:.0f}s){RESET}")
        for r in reasons:
            print(f"         → {r}")
        print(f"         工具：{fmt_tools(result.get('tools_used', []))}")
        print(f"         回應({result.get('type','')})：{fmt_content(result.get('content',''))}")
        results["fail"] += 1
        results["errors"].append({"name": name, "reasons": reasons})

    if case.get("note"):
        print(f"         {YELLOW}ℹ {case['note']}{RESET}")
    print()


# ── 多輪對話測試 ──────────────────────────────────────────────────────────

def run_multi(case: dict):
    name       = case["name"]
    session_id = "test_" + uuid.uuid4().hex[:8]   # 同一個 session 貫穿所有輪次
    turns      = case["turns"]

    print(f"  {YELLOW}⏳{RESET}  {name}  {GRAY}（{len(turns)} 輪對話）{RESET}")

    all_pass    = True
    all_reasons = []
    total_time  = 0

    for i, turn in enumerate(turns, 1):
        question = turn["question"]
        print(f"\033[1A\033[2K", end="")
        print(f"  {YELLOW}⏳{RESET}  {name}  {GRAY}— 第 {i}/{len(turns)} 輪：「{question[:30]}」{RESET}")

        t0      = time.time()
        result  = call_agent(session_id, question)
        elapsed = time.time() - t0
        total_time += elapsed

        reasons = check_turn(result, turn)
        tools   = result.get("tools_used", [])
        content = result.get("content", "")
        rtype   = result.get("type", "")

        if reasons:
            all_pass = False
            for r in reasons:
                all_reasons.append(f"第{i}輪 → {r}")

        # 顯示每輪細節（縮排顯示）
        status = f"{GREEN}✓{RESET}" if not reasons else f"{RED}✗{RESET}"
        print(f"\033[1A\033[2K", end="")
        print(f"         {status} 第{i}輪  {GRAY}({elapsed:.0f}s){RESET}  Q：「{question[:25]}」")
        print(f"              工具：{fmt_tools(tools)}")
        print(f"              回應({rtype})：{fmt_content(content)}")
        if reasons:
            for r in reasons:
                print(f"              {RED}→ {r}{RESET}")

    # 最終判定
    print()
    if all_pass:
        print(f"  {GREEN}✅ PASS{RESET}  {name}  {GRAY}({total_time:.0f}s 總耗時){RESET}")
        results["pass"] += 1
    else:
        print(f"  {RED}❌ FAIL{RESET}  {name}  {GRAY}({total_time:.0f}s 總耗時){RESET}")
        for r in all_reasons:
            print(f"         → {r}")
        results["fail"] += 1
        results["errors"].append({"name": name, "reasons": all_reasons})

    if case.get("note"):
        print(f"         {YELLOW}ℹ {case['note']}{RESET}")
    print()


# ── 主程式 ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case",   type=str,            help="過濾測試名稱")
    parser.add_argument("--single", action="store_true", help="只跑單輪測試")
    parser.add_argument("--multi",  action="store_true", help="只跑多輪對話測試")
    args = parser.parse_args()

    with open(os.path.join(os.path.dirname(__file__), "test_cases.json")) as f:
        data = json.load(f)

    single_cases = data.get("agent_tests", [])
    multi_cases  = data.get("agent_multi_turn_tests", [])

    # 過濾
    if args.case:
        single_cases = [c for c in single_cases if args.case in c["name"]]
        multi_cases  = [c for c in multi_cases  if args.case in c["name"]]
    if args.single:
        multi_cases = []
    if args.multi:
        single_cases = []

    total = len(single_cases) + len(multi_cases)
    print(f"\n{BOLD}=== Layer 2：Agent 整合測試（共 {total} 個）==={RESET}")
    print(f"    API：{API_BASE}")
    print(f"    單輪：{len(single_cases)} 個  多輪對話：{len(multi_cases)} 個\n")

    t0 = time.time()

    if single_cases:
        print(f"{BOLD}── 單輪測試 ────────────────────────{RESET}\n")
        for case in single_cases:
            run_single(case)

    if multi_cases:
        print(f"{BOLD}── 多輪對話測試 ────────────────────{RESET}\n")
        for case in multi_cases:
            run_multi(case)

    total_elapsed = time.time() - t0
    passed = results["pass"]
    failed = results["fail"]
    print(f"{BOLD}結果：{passed}/{passed+failed} 通過  總耗時 {total_elapsed:.0f}s{RESET}\n")

    if failed > 0:
        print(f"{RED}失敗測試：{RESET}")
        for e in results["errors"]:
            print(f"  • {e['name']}: {'; '.join(e['reasons'][:2])}")
        sys.exit(1)


if __name__ == "__main__":
    main()

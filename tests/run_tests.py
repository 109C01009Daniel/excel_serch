"""
測試總入口
執行：python tests/run_tests.py           # 只跑 Layer 1（工具層，快速）
     python tests/run_tests.py --all      # Layer 1 + Layer 2（含 LLM，慢）
     python tests/run_tests.py --layer2   # 只跑 Layer 2
     python tests/run_tests.py --case CRS # 只跑名稱含 CRS 的測試
"""
import sys, os, subprocess, argparse

BOLD  = "\033[1m"
RESET = "\033[0m"
GREEN = "\033[92m"
RED   = "\033[91m"

tests_dir = os.path.dirname(__file__)


def run(script: str, extra_args: list = []) -> int:
    path = os.path.join(tests_dir, script)
    cmd = [sys.executable, path] + extra_args
    result = subprocess.run(cmd)
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description="Excel 智能問答系統 — 自動測試")
    parser.add_argument("--all",    action="store_true", help="執行所有測試（含 LLM）")
    parser.add_argument("--layer2", action="store_true", help="只執行 Layer 2 Agent 測試")
    parser.add_argument("--case",   type=str,            help="過濾測試名稱")
    args = parser.parse_args()

    print(f"\n{BOLD}{'='*50}{RESET}")
    print(f"{BOLD}  Excel 智能問答系統 — 自動測試{RESET}")
    print(f"{BOLD}{'='*50}{RESET}")

    codes = []
    extra = (["--case", args.case] if args.case else [])

    if not args.layer2:
        print(f"\n{BOLD}[Layer 1] 工具層測試{RESET}（不需 LLM，快速）")
        codes.append(run("test_tools.py", extra))

    if args.all or args.layer2:
        print(f"\n{BOLD}[Layer 2] Agent 整合測試{RESET}（需要 LLM，較慢）")
        codes.append(run("test_agent.py", extra))
    else:
        print(f"\n{BOLD}提示：{RESET}加 --all 可執行 Agent 整合測試（需要 LLM）\n")

    overall = sum(codes)
    print(f"\n{BOLD}{'='*50}{RESET}")
    if overall == 0:
        print(f"{GREEN}{BOLD}  所有測試通過 ✅{RESET}")
    else:
        print(f"{RED}{BOLD}  有測試失敗 ❌{RESET}")
    print(f"{BOLD}{'='*50}{RESET}\n")

    sys.exit(overall)


if __name__ == "__main__":
    main()

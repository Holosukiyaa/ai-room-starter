#!/usr/bin/env python3
"""轻量 Git 同步环线引擎（仅用标准库）。

落地四道提交防线（目标本地耗时 <= 3 秒）：
1. 运行态与密钥硬隔离：拦截 .env / 私钥 / 疑似 sk- Key / 编译与运行缓存。
2. 7 项指标体检 + 自动刷新 MAP.md 与 doc_baseline.json。
3. 可选快测命令（从 arch.policy.json 的 sync_loop.fast_test_command 读取）。
4. 零口子文档同步（commit-msg）：改了某房 code/ 或 ports/ 却未改 docs/room.md，
   必须写明 `<房间ID>: 说明未改理由：<至少6字原因>`，禁止 wip/tmp 豁免。
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
for _stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

import check as arch_check  # noqa: E402

SECRET_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")
SECRET_PLACEHOLDERS = ("sk-your", "sk-placeholder", "sk-example", "sk-dummy", "sk-test-placeholder", "sk-xxxx")
FORBIDDEN_KEY_FILES = re.compile(r"(?:^|/)(?:local\.env|.*\.pem|.*\.key|.*_ed25519)$", re.IGNORECASE)

LOOPHOLE_RE = re.compile(
    r"^(?:\[?\s*(?:wip|tmp|temp|test|fix|update|save|checkpoint|draft)\s*\]?\s*[:：\-]?\s*$"
    r"|(?:wip|tmp|temp)\s*[:：]\s*"
    r"|\[wip\]"
    r"|(?:临时|测试|先提交|随便提交|占位)\s*[:：\-]?\s*)",
    re.IGNORECASE,
)
GENERIC_REASONS = {"无", "略", "同上", "不需要", "无需修改", "未改动", "不用改", "暂不改", "wip", "none", "n/a", "todo"}


def run_git(root: Path, args: list[str], *, check: bool = False) -> subprocess.CompletedProcess[bytes]:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=str(root),
        capture_output=True,
        check=False,
    )
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git {' '.join(args)} 失败：{err}")
    return proc


def parse_name_status_z(raw: bytes) -> list[dict[str, str]]:
    if not raw:
        return []
    tokens = [t.decode("utf-8", errors="replace") for t in raw.split(b"\0") if t]
    out: list[dict[str, str]] = []
    i = 0
    while i < len(tokens):
        code = tokens[i][0]
        i += 1
        if code in ("R", "C"):
            if i + 1 >= len(tokens):
                break
            out.append({"status": code, "old_path": tokens[i].replace("\\", "/"), "path": tokens[i + 1].replace("\\", "/")})
            i += 2
        else:
            if i >= len(tokens):
                break
            out.append({"status": code, "path": tokens[i].replace("\\", "/")})
            i += 1
    return out


def get_staged_changes(root: Path) -> list[dict[str, str]]:
    return parse_name_status_z(run_git(root, ["diff", "--cached", "--name-status", "-z"], check=True).stdout)


def check_forbidden_path(rel_path: str, policy: dict[str, Any]) -> str | None:
    norm = rel_path.replace("\\", "/").lstrip("./")
    sync_cfg = policy.get("sync_loop") or {}
    for prefix in sync_cfg.get("forbidden_prefixes", []):
        if norm.startswith(prefix) or f"/{prefix}" in norm:
            return f"禁止提交运行态/构建产物（{prefix}）：{norm}"
    parts = norm.split("/")
    fname = parts[-1].lower()
    if (fname.endswith(".env") and not fname.endswith(".env.example")) or FORBIDDEN_KEY_FILES.search(norm):
        return f"禁止提交密钥或环境文件：{norm}"
    for seg in parts[:-1]:
        if seg == "__pycache__":
            return f"禁止提交缓存目录：{norm}"
        for suf in sync_cfg.get("forbidden_segment_suffixes", []):
            if seg.endswith(suf):
                return f"禁止提交运行态目录（*{suf}）：{norm}"
    if fname.endswith((".pyc", ".pyo")):
        return f"禁止提交字节码缓存：{norm}"
    return None


def scan_staged_secrets(root: Path, staged: list[dict[str, str]], auto_files: set[str]) -> list[str]:
    targets = [e["path"] for e in staged if e["status"] != "D" and e["path"] not in auto_files]
    if not targets:
        return []
    batch_in = "".join(f":{rel}\n" for rel in targets).encode("utf-8")
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", "cat-file", "--batch"],
        cwd=str(root),
        input=batch_in,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    data = proc.stdout
    pos = 0
    findings: list[str] = []
    for rel in targets:
        nl = data.find(b"\n", pos)
        if nl == -1:
            break
        header = data[pos:nl].decode("utf-8", errors="replace").strip()
        pos = nl + 1
        if header.endswith(" missing"):
            continue
        parts = header.rsplit(" ", 2)
        if len(parts) < 3:
            break
        size = int(parts[2])
        blob = data[pos : pos + size]
        pos += size + 1
        if size > 1024 * 1024 or b"\x00" in blob:
            continue
        text = blob.decode("utf-8", errors="ignore")
        for m in SECRET_KEY_RE.finditer(text):
            tok = m.group(0)
            if any(h in tok.lower() for h in SECRET_PLACEHOLDERS):
                continue
            findings.append(f"暂存文件 {rel} 疑似包含真实 API Key（{tok[:8]}...），请移出仓库")
            break
    return findings


def analyze_changes(root: Path, changes: list[dict[str, str]], policy: dict[str, Any]) -> dict[str, Any]:
    rooms = arch_check.discover_rooms(root, policy["roots"])
    rel_to_id = {r["rel"]: r["id"] for r in rooms}
    by_id = {r["id"]: r for r in rooms}
    auto_files = {policy.get("map_file", "MAP.md"), policy.get("baseline_file", "tools/doc_baseline.json")}

    forbidden: list[str] = []
    touched: dict[str, dict[str, Any]] = {}
    deleted_rooms: set[str] = set()

    for entry in changes:
        path = entry["path"]
        status = entry.get("status", "M")
        bad = check_forbidden_path(path, policy)
        if bad:
            forbidden.append(bad)
        if path in auto_files:
            continue
        parts = path.split("/")
        rid, sub = None, None
        for i in range(len(parts), 0, -1):
            cand = "/".join(parts[:i])
            if cand in rel_to_id:
                rid = rel_to_id[cand]
                sub = "/".join(parts[i:])
                break
        if not rid or not sub:
            continue
        bucket = touched.setdefault(rid, {"id": rid, "name": by_id[rid]["name"], "impl": False, "doc": False})
        if sub == "ports/room.json" and status == "D":
            deleted_rooms.add(rid)
        elif sub.startswith(("code/", "ports/")):
            bucket["impl"] = True
        elif sub == "docs/room.md":
            bucket["doc"] = True

    need_reason = sorted(rid for rid, b in touched.items() if b["impl"] and not b["doc"] and rid not in deleted_rooms)
    doc_synced = sorted(rid for rid, b in touched.items() if b["impl"] and b["doc"])
    return {
        "forbidden": forbidden,
        "touched": touched,
        "need_reason": need_reason,
        "doc_synced": doc_synced,
        "auto_files": auto_files,
    }


def validate_commit_message(message: str, analysis: dict[str, Any]) -> list[str]:
    cleaned = "\n".join(ln for ln in message.splitlines() if not ln.lstrip().startswith("#")).strip()
    errors: list[str] = []
    if not cleaned:
        return ["提交信息不能为空。"]
    first_line = cleaned.splitlines()[0].strip()
    if len(re.sub(r"\s+", "", cleaned)) < 8:
        errors.append("提交信息过短（至少 8 个非空白字符）。")
    if LOOPHOLE_RE.match(first_line):
        errors.append(f'禁止使用临时豁免前缀（"{first_line}"），请写明真实改动内容。')

    for rid in analysis["need_reason"]:
        pat = re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(rid)}(?![A-Za-z0-9_])\s*[:：]\s*说明未改理由\s*[:：]\s*([^\r\n]+)",
            re.IGNORECASE,
        )
        m = pat.search(cleaned)
        rname = analysis["touched"][rid]["name"]
        if not m:
            errors.append(
                f"房间 [{rid} {rname}] 改动了 code/ 或 ports/ 但未改 docs/room.md，"
                f"请在提交信息中写明：`{rid}: 说明未改理由：<至少6字原因>`"
            )
            continue
        reason = re.sub(r"\s+", "", m.group(1).strip())
        if len(reason) < 6 or reason.lower() in GENERIC_REASONS:
            errors.append(f"房间 [{rid} {rname}] 的未改理由过于敷衍，请写清至少 6 字具体原因。")

    if 1 <= len(analysis["doc_synced"]) <= 5:
        for rid in analysis["doc_synced"]:
            if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(rid)}(?![A-Za-z0-9_])", cleaned):
                rname = analysis["touched"][rid]["name"]
                errors.append(f"房间 [{rid} {rname}] 已同步修改，请在提交信息中提及房间号 `{rid}` 方便回溯。")
    return errors


def run_fast_tests(root: Path, policy: dict[str, Any]) -> tuple[bool, float, str]:
    cmd = (policy.get("sync_loop") or {}).get("fast_test_command")
    if not cmd:
        return True, 0.0, ""
    cmd_list = [str(x) for x in cmd]
    if cmd_list[0] in ("python", "python3"):
        cmd_list[0] = sys.executable
    t0 = time.perf_counter()
    proc = subprocess.run(cmd_list, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
    elapsed = round(time.perf_counter() - t0, 3)
    output = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode == 0, elapsed, output


def hook_pre_commit(root: Path) -> int:
    t0 = time.perf_counter()
    policy = arch_check.load_policy(root)
    staged = get_staged_changes(root)
    if not staged:
        return 0

    analysis = analyze_changes(root, staged, policy)
    errors = list(analysis["forbidden"]) + scan_staged_secrets(root, staged, analysis["auto_files"])
    if errors:
        print("[pre-commit 拦截]", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    code, _ = arch_check.run_check(root, record_baseline=True, write_map=True)
    if code != 0:
        return 1

    map_file = policy.get("map_file", "MAP.md")
    baseline_file = policy.get("baseline_file", "tools/doc_baseline.json")
    run_git(root, ["add", map_file, baseline_file], check=True)

    ok_test, test_sec, test_out = run_fast_tests(root, policy)
    if not ok_test:
        print("[pre-commit 拦截] 快测未通过：", file=sys.stderr)
        print("\n".join(test_out.splitlines()[-25:]), file=sys.stderr)
        return 1

    total_sec = round(time.perf_counter() - t0, 3)
    max_sec = float((policy.get("soft_gates") or {}).get("max_fast_gate_seconds", 3.0))
    warn_suffix = f"（提示：超过 {max_sec}s 建议将慢测试移到 CI）" if total_sec > max_sec else ""
    print(f"[pre-commit] 通过（总计 {total_sec}s，其中快测 {test_sec}s）{warn_suffix}。")
    return 0


def hook_commit_msg(root: Path, msg_file: Path) -> int:
    policy = arch_check.load_policy(root)
    message = msg_file.read_text(encoding="utf-8-sig")
    staged = get_staged_changes(root)
    analysis = analyze_changes(root, staged, policy)
    errors = validate_commit_message(message, analysis)
    if errors:
        print("[commit-msg 拦截]", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print("[commit-msg] 文档同步核验通过。")
    return 0


def install_hooks(root: Path) -> int:
    hooks = root / ".githooks"
    hooks.mkdir(parents=True, exist_ok=True)
    (hooks / "pre-commit").write_text(
        "#!/bin/sh\nset -e\nPYTHONUTF8=1 python -B tools/sync_loop.py hook-pre-commit\n",
        encoding="utf-8",
        newline="\n",
    )
    (hooks / "commit-msg").write_text(
        '#!/bin/sh\nset -e\nPYTHONUTF8=1 python -B tools/sync_loop.py hook-commit-msg "$1"\n',
        encoding="utf-8",
        newline="\n",
    )
    run_git(root, ["config", "core.hooksPath", ".githooks"], check=True)
    run_git(root, ["config", "core.quotepath", "false"], check=True)
    print("已启用 .githooks（core.hooksPath = .githooks）。")
    return 0


def cmd_status(root: Path) -> int:
    policy = arch_check.load_policy(root)
    staged = get_staged_changes(root)
    analysis = analyze_changes(root, staged, policy)
    print(json.dumps({
        "staged_count": len(staged),
        "rooms_doc_synced": analysis["doc_synced"],
        "rooms_need_doc_or_reason": analysis["need_reason"],
        "forbidden": analysis["forbidden"],
    }, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI-Room 轻量 Git 同步环线")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="工程根目录")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("install-hooks", help="安装并启用 .githooks")
    sub.add_parser("status", help="查看当前暂存区涉及的房间与文档同步状态")
    sub.add_parser("hook-pre-commit", help="Git pre-commit 钩子")
    p_cm = sub.add_parser("hook-commit-msg", help="Git commit-msg 钩子")
    p_cm.add_argument("msg_file", type=Path)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.cmd == "install-hooks":
        return install_hooks(root)
    if args.cmd == "status":
        return cmd_status(root)
    if args.cmd == "hook-pre-commit":
        return hook_pre_commit(root)
    if args.cmd == "hook-commit-msg":
        return hook_commit_msg(root, args.msg_file)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

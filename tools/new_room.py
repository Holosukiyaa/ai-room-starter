#!/usr/bin/env python3
"""一键创建标准三格房间脚手架（支持 py / ts / js / rs，仅用标准库）。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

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

SAFE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
SAFE_ID_RE = re.compile(r"^[A-Z][A-Za-z0-9]{1,8}$")

TEMPLATES: dict[str, dict[str, str]] = {
    "py": {
        "ext": "py",
        "port": '"""{id} {title} · 薄导出门面（仅暴露对外契约，跨房依赖一律在此注入）。"""\nfrom ..code.impl import run\n\n__all__ = ["run"]\n',
        "impl": '"""{id} {title} · 纯内部实现（严禁跨房 import）。"""\nfrom __future__ import annotations\n\n\ndef run() -> str:\n    raise NotImplementedError("TODO: 实现 {id} {title}")\n',
    },
    "ts": {
        "ext": "ts",
        "port": '// {id} {title} · 薄导出门面（跨房依赖一律在此装配，保持薄契约）。\nexport {{ run }} from "../code/impl";\n',
        "impl": '// {id} {title} · 纯内部实现（严禁跨房 import）。\nexport function run(): string {{\n  throw new Error("TODO: 实现 {id} {title}");\n}}\n',
    },
    "js": {
        "ext": "mjs",
        "port": '// {id} {title} · 薄导出门面（跨房依赖一律在此装配）。\nexport {{ run }} from "../code/impl.mjs";\n',
        "impl": '// {id} {title} · 纯内部实现（严禁跨房 import）。\nexport function run() {{\n  throw new Error("TODO: 实现 {id} {title}");\n}}\n',
    },
    "rs": {
        "ext": "rs",
        "port": '//! {id} {title} · 薄导出门面（在 src/lib.rs 中以 #[path] 挂载）。\n\n#[path = "../code/impl.rs"]\nmod actual;\n\npub use actual::run;\n',
        "impl": '//! {id} {title} · 纯内部实现（严禁 use crate::... 跨房引用）。\n\npub fn run() -> Result<(), String> {{\n    Err("TODO: 实现 {id} {title}".into())\n}}\n',
    },
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="一键生成标准三格房间（ports/ + code/ + docs/）")
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1], help="仓库根目录")
    parser.add_argument("--root", required=True, help="顶层域目录名（须在 arch.policy.json 的 roots 中，如 core / app）")
    parser.add_argument("--name", required=True, help="房间目录名（小写字母+下划线，如 billing_engine）")
    parser.add_argument("--id", required=True, help="唯一房间编号（如 C2 / A2）")
    parser.add_argument("--title", required=True, help="房间中文名（4~10 字）")
    parser.add_argument("--summary", default="待补充：一句话描述本房职责与输入输出。", help="房间一句话摘要")
    parser.add_argument("--lang", choices=("py", "ts", "js", "rs"), default="py", help="目标语言模板（默认 py）")
    args = parser.parse_args(argv)

    root = args.project_root.resolve()
    policy = arch_check.load_policy(root)
    if args.root not in policy["roots"]:
        print(f"错误：顶层域 `{args.root}` 不在 arch.policy.json 的 roots（{policy['roots']}）中。", file=sys.stderr)
        return 1
    if not SAFE_NAME_RE.match(args.name):
        print(f"错误：房间名 `{args.name}` 必须匹配 {SAFE_NAME_RE.pattern}", file=sys.stderr)
        return 1
    if not SAFE_ID_RE.match(args.id):
        print(f"错误：房间编号 `{args.id}` 必须匹配 {SAFE_ID_RE.pattern}（如 C2、A1）", file=sys.stderr)
        return 1

    existing = arch_check.discover_rooms(root, policy["roots"])
    if any(r["id"] == args.id for r in existing):
        print(f"错误：房间编号 `{args.id}` 已存在。", file=sys.stderr)
        return 1

    room_dir = root / args.root / args.name
    if room_dir.exists():
        print(f"错误：目录已存在：{room_dir}", file=sys.stderr)
        return 1

    tpl = TEMPLATES[args.lang]
    ext = tpl["ext"]
    for sub in ("ports", "code", "docs"):
        (room_dir / sub).mkdir(parents=True, exist_ok=True)

    meta = {
        "id": args.id,
        "name": args.title,
        "status": "骨架",
        "summary": args.summary,
        "inputs": ["待补充：输入参数或事件"],
        "outputs": ["待补充：返回值或副作用"],
        "connections": [],
        "division": {
            "为什么要单独拆一间": "独立职责边界与变化原因，缩小 AI 修改半径。",
            "这间房负责什么": args.summary,
            "相邻房间负责什么": "由调用方通过本房 ports/ 接入。",
        },
    }
    (room_dir / "ports" / "room.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (room_dir / "ports" / f"entry.{ext}").write_text(
        tpl["port"].format(id=args.id, title=args.title), encoding="utf-8", newline="\n"
    )
    (room_dir / "code" / f"impl.{ext}").write_text(
        tpl["impl"].format(id=args.id, title=args.title), encoding="utf-8", newline="\n"
    )
    (room_dir / "docs" / "room.md").write_text(
        f"# {args.title}（{args.id}）\n\n"
        f"{args.summary}\n\n"
        f"- **对外入口**：`ports/entry.{ext}`\n"
        f"- **边界雷区**：待补充（保持 600 字以内速读卡）。\n",
        encoding="utf-8",
        newline="\n",
    )

    print(f"已创建房间 [{args.id} {args.title}]：{room_dir.relative_to(root).as_posix()}")
    if args.lang == "rs":
        print(f'提示：请在 src/lib.rs 中追加：#[path = "../{args.root}/{args.name}/ports/entry.rs"] pub mod {args.name};')

    code, _ = arch_check.run_check(root, write_map=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

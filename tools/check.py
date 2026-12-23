#!/usr/bin/env python3
"""薄契约浅树房间式架构 · 7 项指标自动化体检与 MAP.md 生成器（仅用 Python 标准库）。

硬红线（阻断，返回码 1）：
  1. 三格完整 & 越界私联 = 0：`code/` 严禁跨房引用；`ports/` 跨房必须走对方 `ports/`。
  2. 连接真实性对账 = 0：`ports/` 真实跨房引用必须全部登记在 `ports/room.json`。
  3. 速读卡体积硬上限：`docs/room.md` 不超过 `max_doc_bytes` 且有效字符不超过 `max_doc_chars`。

黄灯区间（预警，不阻断）：
  4. 单房间体量 `s`：绿区 300~700 行，过碎 (<100，非骨架/非豁免) 或过胖 (>1000) 亮黄灯。
  5. 目录有效深度 `d`：建议 <= 2 层（`root/room`）。
  6. 门面/胶水占比 `γ`：全仓 `ports/` 代码占比建议 <= 15%（> 20% 亮黄灯）。
  7. 快门禁耗时 `t_gate`：超过阈值提醒精简本地检查。
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import time
from typing import Any

for _stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

CONTENT_DIRS = ("ports", "code", "docs")
CODE_EXTS = (".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".rs")
JS_EXTS = (".js", ".mjs", ".ts", ".tsx", ".jsx")
IGNORE_DIRS = {"__pycache__", "node_modules", "target", ".git", "dist", "build"}

JS_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[\s\S]*?\s+from\s+)?|export\s+[\s\S]*?\s+from\s+|require\s*\(\s*)["'](\.[^"']+)["']"""
)
RUST_PATH_MOD_RE = re.compile(
    r"""#\[path\s*=\s*"([^"]+)"\]\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+([A-Za-z0-9_]+)\s*;"""
)
RUST_CRATE_USE_RE = re.compile(r"""\bcrate::([A-Za-z0-9_]+)(?:::([A-Za-z0-9_]+))?""")


def load_policy(root: Path) -> dict[str, Any]:
    policy_path = root / "arch.policy.json"
    if not policy_path.is_file():
        raise RuntimeError(f"缺少 arch.policy.json：{policy_path}")
    policy = json.loads(policy_path.read_text(encoding="utf-8-sig"))
    roots = policy.get("roots")
    if not isinstance(roots, list) or not roots:
        raise RuntimeError("arch.policy.json 中 roots 必须为非空数组")
    return policy


def count_lines(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8-sig").splitlines())
    except (OSError, UnicodeDecodeError):
        return 0


def sha256_dirs(directories: list[tuple[str, Path]], exts: tuple[str, ...]) -> str:
    h = hashlib.sha256()
    for label, directory in directories:
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*")):
            if any(p in IGNORE_DIRS for p in path.parts) or not path.is_file():
                continue
            if path.suffix.lower() not in exts:
                continue
            rel = f"{label}/{path.relative_to(directory).as_posix()}"
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            h.update(path.read_bytes())
            h.update(b"\0")
    return h.hexdigest()


def discover_rooms(root: Path, root_names: list[str]) -> list[dict[str, Any]]:
    rooms: list[dict[str, Any]] = []
    for top in root_names:
        base = root / top
        if not base.is_dir():
            continue
        for meta_path in sorted(base.rglob("ports/room.json")):
            if any(p in IGNORE_DIRS for p in meta_path.parts):
                continue
            room_dir = meta_path.parents[1]
            meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
            rel = room_dir.relative_to(root).as_posix()
            rooms.append({
                "id": str(meta.get("id", "")),
                "name": str(meta.get("name", room_dir.name)),
                "root": top,
                "dir": room_dir,
                "rel": rel,
                "depth": len(rel.split("/")),
                "meta": meta,
            })
    return rooms


def owner_room_for_path(path: Path, root: Path, rel_to_id: dict[str, str]) -> str | None:
    try:
        rel_parts = path.resolve().relative_to(root.resolve()).parts
    except ValueError:
        return None
    for i in range(len(rel_parts), 0, -1):
        cand = "/".join(rel_parts[:i])
        if cand in rel_to_id:
            return rel_to_id[cand]
    return None


def discover_rust_mod_map(root: Path) -> dict[str, Path]:
    lib_rs = root / "src" / "lib.rs"
    mod_map: dict[str, Path] = {}
    if not lib_rs.is_file():
        return mod_map
    text = lib_rs.read_text(encoding="utf-8-sig")
    for m in RUST_PATH_MOD_RE.finditer(text):
        rel_path, mod_name = m.group(1), m.group(2)
        target = (lib_rs.parent / rel_path).resolve()
        if target.is_file():
            mod_map[mod_name] = target
    return mod_map


def strip_rust_comments_and_tests(source: str) -> str:
    cleaned = re.sub(r"//[^\n]*|/\*[\s\S]*?\*/", " ", source)
    cleaned = re.sub(r'"(?:\\.|[^"\\])*"', '""', cleaned)
    out: list[str] = []
    i = 0
    n = len(cleaned)
    marker = "#[cfg(test)]"
    while i < n:
        pos = cleaned.find(marker, i)
        if pos == -1:
            out.append(cleaned[i:])
            break
        out.append(cleaned[i:pos])
        j = pos + len(marker)
        brace = cleaned.find("{", j)
        semi = cleaned.find(";", j)
        if semi != -1 and (brace == -1 or semi < brace):
            i = semi + 1
            continue
        if brace == -1:
            break
        depth = 0
        k = brace
        while k < n:
            if cleaned[k] == "{":
                depth += 1
            elif cleaned[k] == "}":
                depth -= 1
                if depth == 0:
                    k += 1
                    break
            k += 1
        i = k
    return "".join(out)


def extract_rust_imports(rs_path: Path, mod_map: dict[str, Path]) -> list[Path]:
    source = strip_rust_comments_and_tests(rs_path.read_text(encoding="utf-8-sig"))
    targets: list[Path] = []
    seen: set[Path] = set()
    for m in RUST_CRATE_USE_RE.finditer(source):
        mod_name = m.group(1)
        if mod_name in mod_map and mod_map[mod_name] not in seen:
            seen.add(mod_map[mod_name])
            targets.append(mod_map[mod_name])
    idx = 0
    while True:
        pos = source.find("crate::{", idx)
        if pos == -1:
            break
        depth = 0
        start = pos + len("crate::{")
        end = start
        buf: list[str] = []
        for i in range(start, len(source)):
            ch = source[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                if depth == 0:
                    end = i
                    break
                depth -= 1
            elif depth == 0:
                buf.append(ch)
        for item in "".join(buf).split(","):
            head = item.strip().split("::", 1)[0].split(" as ", 1)[0].strip()
            if head in mod_map and mod_map[head] not in seen:
                seen.add(mod_map[head])
                targets.append(mod_map[head])
        idx = end + 1
    return targets


def extract_python_imports(py_path: Path, root: Path, root_names: set[str]) -> tuple[list[Path], list[str]]:
    source = py_path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source, filename=str(py_path))
    rel = py_path.relative_to(root)
    pkg = ".".join(rel.parts[:-1])
    targets: list[Path] = []
    forbidden: list[str] = []

    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            raw = "." * node.level + (node.module or "")
            try:
                resolved = importlib.util.resolve_name(raw, pkg) if node.level else raw
            except ValueError:
                resolved = raw
            names = [resolved]
            if node.level and not node.module:
                # 处理 `from .. import sibling`
                for alias in node.names:
                    names.append(f"{resolved}.{alias.name}" if resolved else alias.name)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in {"eval", "exec", "__import__"}:
                forbidden.append(f"{rel.as_posix()}:{node.lineno} 禁止动态调用 {node.func.id}()")

        for target in names:
            parts = [p for p in target.split(".") if p]
            if not parts or parts[0] not in root_names:
                continue
            cand = root.joinpath(*parts).with_suffix(".py")
            if not cand.is_file():
                cand = root.joinpath(*parts, "__init__.py")
            if not cand.is_file() and root.joinpath(*parts).is_dir():
                # 指向包目录（如 namespace package）
                cand = root.joinpath(*parts)
            if cand.exists():
                targets.append(cand)
    return targets, forbidden


def extract_js_imports(js_path: Path) -> list[Path]:
    source = js_path.read_text(encoding="utf-8-sig")
    targets: list[Path] = []
    for match in JS_IMPORT_RE.finditer(source):
        spec = match.group(1)
        base = (js_path.parent / spec).resolve()
        if base.is_file():
            targets.append(base)
            continue
        for ext in JS_EXTS:
            cand = Path(str(base) + ext)
            if cand.is_file():
                targets.append(cand)
                break
            idx = base / ("index" + ext)
            if idx.is_file():
                targets.append(idx)
                break
    return targets


def scan_dir_imports(
    directory: Path,
    root: Path,
    root_name_set: set[str],
    rust_mod_map: dict[str, Path],
) -> tuple[list[tuple[Path, Path]], list[str], int]:
    """扫描目录下所有源码文件，返回 ([(源文件路径, 目标路径)], 违规调用列表, 代码总行数)。"""
    refs: list[tuple[Path, Path]] = []
    bad_calls: list[str] = []
    lines = 0
    if not directory.is_dir():
        return refs, bad_calls, lines

    for src in sorted(directory.rglob("*")):
        if any(p in IGNORE_DIRS for p in src.parts) or not src.is_file():
            continue
        if src.suffix.lower() not in CODE_EXTS:
            continue
        lines += count_lines(src)
        if src.stem in {"self_test", "test"}:
            continue
        targets: list[Path] = []
        if src.suffix == ".py":
            targets, bc = extract_python_imports(src, root, root_name_set)
            bad_calls.extend(bc)
        elif src.suffix in JS_EXTS:
            targets = extract_js_imports(src)
        elif src.suffix == ".rs":
            targets = extract_rust_imports(src, rust_mod_map)
        for t in targets:
            refs.append((src, t))
    return refs, bad_calls, lines


def build_baseline(rooms: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    snap: dict[str, dict[str, str]] = {}
    for room in rooms:
        snap[room["id"]] = {
            "name": room["name"],
            "rel": room["rel"],
            "code_sha256": sha256_dirs(
                [("code", room["dir"] / "code"), ("ports", room["dir"] / "ports")],
                CODE_EXTS,
            ),
            "docs_sha256": sha256_dirs([("docs", room["dir"] / "docs")], (".md",)),
        }
    return snap


def render_map_md(policy: dict[str, Any], rooms: list[dict[str, Any]], metrics: dict[str, Any]) -> str:
    root_labels = policy.get("root_labels") or {}
    lines: list[str] = [
        f"# {policy.get('project_name', 'Project')} · 全景房间地图（MAP）",
        "",
        "> 自动生成（`python -B tools/check.py --write-map`），供 AI 第一跳快速定位。请勿手工编辑。",
        "",
        f"- **总房间数**：`{metrics['room_count']}` 间 ｜ **总代码量**：`{metrics['total_lines']}` 行（`code/` `{metrics['code_lines']}` 行 + `ports/` `{metrics['ports_lines']}` 行，门面占比 `γ = {metrics['ports_ratio'] * 100:.1f}%`）",
        f"- **单房体积**：平均 `{metrics['avg_room_lines']}` 行 ｜ 最大 `{metrics['max_room_lines']}` 行 ｜ 甜区范围 `{policy['soft_gates']['sweet_spot_min']}~{policy['soft_gates']['sweet_spot_max']}` 行",
        "",
    ]

    for root_name in policy["roots"]:
        label = root_labels.get(root_name, root_name)
        group = [r for r in rooms if r["root"] == root_name]
        lines.append(f"## `{root_name}/` — {label}")
        lines.append("")
        if not group:
            lines.append("_暂无房间。运行 `python -B tools/new_room.py` 创建。_")
            lines.append("")
            continue
        lines.append("| ID | 房间 | 路径 | 行数 (code/ports) | 依赖 | 一句话职责 |")
        lines.append("| :--- | :--- | :--- | :---: | :--- | :--- |")
        for r in group:
            conns = ", ".join(sorted({c["to"] for c in r["meta"].get("connections", [])})) or "-"
            summary = str(r["meta"].get("summary", "")).replace("|", "\\|").replace("\n", " ")
            stat = f"{r['total_lines']} ({r['code_lines']}/{r['ports_lines']})"
            lines.append(f"| `{r['id']}` | {r['name']} | `{r['rel']}` | {stat} | {conns} | {summary} |")
        lines.append("")

    edges: list[str] = []
    for r in rooms:
        for c in r["meta"].get("connections", []):
            edges.append(f"    {r['id']}[\"{r['id']} {r['name']}\"] -->|{c.get('kind', 'call')}| {c['to']}")
    if edges:
        lines.extend([
            "## 跨房依赖图（与 `ports/` 代码实时对账）",
            "",
            "```mermaid",
            "flowchart LR",
            *edges,
            "```",
            "",
        ])
    return "\n".join(lines)


def run_check(
    root: Path,
    *,
    record_baseline: bool = False,
    write_map: bool = False,
    json_out: bool = False,
) -> tuple[int, dict[str, Any]]:
    t0 = time.perf_counter()
    policy = load_policy(root)
    hard = policy.get("hard_gates", {})
    soft = policy.get("soft_gates", {})
    waivers = (policy.get("waivers") or {}).get("rooms") or {}

    root_names = [str(r) for r in policy["roots"]]
    root_name_set = set(root_names)
    rooms = discover_rooms(root, root_names)

    errors: list[str] = []
    warnings: list[str] = []

    if not rooms:
        errors.append(f"未在 {root_names} 下发现任何房间（需包含 ports/room.json）。")
        report = {"ok": False, "errors": errors, "warnings": warnings, "metrics": {}}
        return 1, report

    # 检查重复房间 ID
    seen_ids: dict[str, str] = {}
    for r in rooms:
        if not r["id"]:
            errors.append(f"[{r['rel']}] ports/room.json 缺少非空 id")
        elif r["id"] in seen_ids:
            errors.append(f"重复房间 ID `{r['id']}`：{seen_ids[r['id']]} 与 {r['rel']}")
        else:
            seen_ids[r["id"]] = r["rel"]

    rel_to_id = {r["rel"]: r["id"] for r in rooms}
    id_to_name = {r["id"]: r["name"] for r in rooms}
    rust_mod_map = discover_rust_mod_map(root)

    max_doc_bytes = int(hard.get("max_doc_bytes", 2048))
    max_doc_chars = int(hard.get("max_doc_chars", 600))
    min_room_lines = int(soft.get("min_room_lines", 100))
    max_room_lines_warn = int(soft.get("max_room_lines_warn", 1000))
    max_depth = int(soft.get("max_depth", 2))
    max_ports_ratio = float(soft.get("max_ports_ratio_warn", 0.20))
    max_fast_sec = float(soft.get("max_fast_gate_seconds", 3.0))

    total_code_lines = 0
    total_ports_lines = 0

    for room in rooms:
        rdir: Path = room["dir"]
        rid, rname = room["id"], room["name"]
        meta = room["meta"]

        # [硬红线 1a] 三格完整 + 元数据必填项
        for part in CONTENT_DIRS:
            if not (rdir / part).is_dir():
                errors.append(f"[{rid} {rname}] 缺少分区目录：{part}/")
        for req_key in ("id", "name", "summary"):
            if not isinstance(meta.get(req_key), str) or not meta[req_key].strip():
                errors.append(f"[{rid} {rname}] ports/room.json 缺少非空字段 `{req_key}`")
        if hard.get("require_division", True):
            div = meta.get("division")
            if not isinstance(div, dict) or not div:
                errors.append(f"[{rid} {rname}] ports/room.json 必须填写 `division` 拆分依据")

        # [硬红线 3] 速读卡存在且按字数+字节受控（堵死超长段落）
        doc_file = rdir / "docs" / "room.md"
        if not doc_file.is_file():
            errors.append(f"[{rid} {rname}] 缺少 docs/room.md")
        else:
            raw_bytes = doc_file.read_bytes()
            text = raw_bytes.decode("utf-8-sig", errors="replace").strip()
            non_ws_chars = len(re.sub(r"\s+", "", text))
            if not text:
                errors.append(f"[{rid} {rname}] docs/room.md 不能为空")
            if len(raw_bytes) > max_doc_bytes or non_ws_chars > max_doc_chars:
                errors.append(
                    f"[{rid} {rname}] docs/room.md 超出速读卡上限（当前 {non_ws_chars} 字 / {len(raw_bytes)} B，"
                    f"硬上限 <= {max_doc_chars} 字且 <= {max_doc_bytes} B），请精简为速读卡"
                )

        # [硬红线 1b] code/ 严禁跨房私联
        code_refs, code_bad, code_lines = scan_dir_imports(rdir / "code", root, root_name_set, rust_mod_map)
        errors.extend(code_bad)
        if hard.get("forbid_cross_room_in_code", True):
            for src, tpath in code_refs:
                target_rid = owner_room_for_path(tpath, root, rel_to_id)
                if target_rid and target_rid != rid:
                    errors.append(
                        f"[{rid} {rname}] 越界私联：{src.relative_to(root).as_posix()} 直接引用了 "
                        f"[{target_rid} {id_to_name[target_rid]}]，请收口到 ports/"
                    )

        # [硬红线 1c & 2] ports/ 跨房走对方 ports/ 大门 & 与 room.json 实时对账
        port_refs, port_bad, port_lines = scan_dir_imports(rdir / "ports", root, root_name_set, rust_mod_map)
        errors.extend(port_bad)
        declared_conns = meta.get("connections", [])
        if not isinstance(declared_conns, list):
            errors.append(f"[{rid} {rname}] ports/room.json 的 connections 必须为数组")
            declared_conns = []

        declared_targets: set[str] = set()
        for idx, conn in enumerate(declared_conns):
            if not isinstance(conn, dict) or not conn.get("to"):
                errors.append(f"[{rid} {rname}] connections[{idx}] 缺少目标 `to`")
                continue
            target_id = str(conn["to"])
            declared_targets.add(target_id)
            if target_id not in seen_ids:
                errors.append(f"[{rid} {rname}] connections[{idx}] 指向不存在的房间 `{target_id}`")

        actual_targets: set[str] = set()
        for src, tpath in port_refs:
            target_rid = owner_room_for_path(tpath, root, rel_to_id)
            if target_rid and target_rid != rid:
                actual_targets.add(target_rid)
                rel_t = tpath.resolve().relative_to(root.resolve())
                if hard.get("require_ports_gateway", True) and "ports" not in rel_t.parts:
                    errors.append(
                        f"[{rid} {rname}] 绕过大门：{src.relative_to(root).as_posix()} 直接引用了 "
                        f"{rel_t.as_posix()}（必须通过对方 ports/ 导入）"
                    )

        if hard.get("require_declared_connections", True):
            for missing in sorted(actual_targets - declared_targets):
                errors.append(
                    f"[{rid} {rname}] 连接漏报：ports/ 引用了 [{missing} {id_to_name[missing]}]，但 ports/room.json 未声明"
                )
        declared_calls = {c["to"] for c in declared_conns if isinstance(c, dict) and c.get("kind", "call") == "call"}
        if meta.get("status") != "骨架":
            for extra in sorted(declared_calls - actual_targets):
                warnings.append(
                    f"[{rid} {rname}] 声明调用 [{extra}] 但 ports/ 未直接导入（如为外部注入可忽略）"
                )

        room["code_lines"] = code_lines
        room["ports_lines"] = port_lines
        room["total_lines"] = code_lines + port_lines
        total_code_lines += code_lines
        total_ports_lines += port_lines

        # [黄灯 4] 单房间代码量区间（300~700 甜区，<100 或 >1000 预警）
        if rid not in waivers:
            if room["total_lines"] > max_room_lines_warn:
                warnings.append(
                    f"[{rid} {rname}] 单房已达 {room['total_lines']} 行（>{max_room_lines_warn} 行黄灯），"
                    f"建议按状态机/职责拆分，或确属高内聚则在 arch.policy.json 的 waivers 登记"
                )
            elif meta.get("status") != "骨架" and 0 < room["total_lines"] < min_room_lines:
                warnings.append(
                    f"[{rid} {rname}] 仅 {room['total_lines']} 行（<{min_room_lines} 行碎片黄灯），避免拆太碎增加跨房税"
                )

        # [黄灯 5] 目录深度 <= 2
        if room["depth"] > max_depth:
            warnings.append(
                f"[{rid} {rname}] 目录深度为 {room['depth']}（{room['rel']}），建议压平到 <= {max_depth} 层"
            )

    # [黄灯 6] 全仓门面/胶水占比 γ（总行数 >= 300 时启用预警，避免刚起步的空骨架误报）
    total_lines = total_code_lines + total_ports_lines
    ports_ratio = (total_ports_lines / total_lines) if total_lines > 0 else 0.0
    if total_lines >= 300 and ports_ratio > max_ports_ratio:
        warnings.append(
            f"全仓门面占比 γ = {ports_ratio * 100:.1f}%（>{max_ports_ratio * 100:.0f}% 黄灯），"
            f"请优先用薄导出边界，避免手写大量透传样板代码"
        )

    # 文档防过期哈希基线
    baseline_rel = policy.get("baseline_file", "tools/doc_baseline.json")
    baseline_path = root / baseline_rel
    current_snap = build_baseline(rooms)
    if record_baseline:
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(json.dumps(current_snap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    elif baseline_path.is_file():
        old_snap = json.loads(baseline_path.read_text(encoding="utf-8-sig"))
        for rid, cur in current_snap.items():
            prev = old_snap.get(rid)
            if not prev:
                warnings.append(f"[{rid} {cur['name']}] 新增房间尚未写入文档基线（可运行 --record-baseline）")
            elif prev["code_sha256"] != cur["code_sha256"] and prev["docs_sha256"] == cur["docs_sha256"]:
                warnings.append(f"[{rid} {cur['name']}] 代码已改动但 docs/room.md 未更新，请确认速读卡是否仍准确")
    else:
        warnings.append("尚未生成文档防过期基线，可运行：python -B tools/check.py --record-baseline --write-map")

    metrics = {
        "room_count": len(rooms),
        "code_lines": total_code_lines,
        "ports_lines": total_ports_lines,
        "total_lines": total_lines,
        "ports_ratio": round(ports_ratio, 4),
        "avg_room_lines": round(total_lines / len(rooms), 1),
        "max_room_lines": max(r["total_lines"] for r in rooms),
    }

    if write_map and not errors:
        map_path = root / policy.get("map_file", "MAP.md")
        map_path.write_text(render_map_md(policy, rooms, metrics), encoding="utf-8", newline="\n")

    # [黄灯 7] 快门禁耗时
    elapsed = round(time.perf_counter() - t0, 3)
    metrics["elapsed_sec"] = elapsed
    if elapsed > max_fast_sec:
        warnings.append(f"体检耗时 {elapsed}s（>{max_fast_sec}s 黄灯），请检查是否扫描了未忽略的产物目录")

    ok = len(errors) == 0
    report = {"ok": ok, "errors": errors, "warnings": warnings, "metrics": metrics}
    if json_out:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"=== AI-Room 架构体检（{len(rooms)} 间房 · {total_lines} 行 · γ={ports_ratio * 100:.1f}% · {elapsed}s）===")
        print(f"1. 硬红线门禁：{'通过' if ok else f'拦截 {len(errors)} 处'}")
        for err in errors:
            print(f"   [阻断] {err}")
        print(f"2. 黄灯区间提示：{len(warnings)} 条")
        for warn in warnings:
            print(f"   [黄灯] {warn}")
        if write_map and ok:
            print(f"3. 已刷新全景地图：{policy.get('map_file', 'MAP.md')}")
        print("结论：通过。" if ok else "结论：未通过，请先修复阻断项。", file=sys.stdout if ok else sys.stderr)
    return (0 if ok else 1), report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI-Room 7 项架构指标体检与 MAP.md 生成器")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="工程根目录")
    parser.add_argument("--record-baseline", action="store_true", help="刷新文档防过期哈希基线")
    parser.add_argument("--write-map", action="store_true", help="刷新根目录 MAP.md 全景地图")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    args = parser.parse_args(argv)
    code, _ = run_check(
        args.root.resolve(),
        record_baseline=args.record_baseline,
        write_map=args.write_map,
        json_out=args.json,
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())

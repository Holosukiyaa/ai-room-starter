#!/usr/bin/env python3
"""房间式施工工具（只用标准库，Python >= 3.11）。用法：python tools/rooms.py <命令>，不带参数看帮助。"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        with contextlib.suppress(OSError, ValueError):
            _s.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = "待填写"  # 出现在 ROOM.md 或 room.toml 里就说明模板还没写完
LOCK_FILE = "rooms.lock"
MAP_FILE = "MAP.md"
ID_RE = re.compile(r"^[A-Z][A-Za-z0-9]{0,7}$")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
BANNED_CALLS = {"__import__", "eval", "exec"}
BANNED_ATTR_CALLS = {"import_module", "spec_from_file_location", "module_from_spec"}
# 能绕过普通 import 的模块：房间里一律不准导入
BANNED_MODULES = {"importlib", "imp", "runpy", "pkgutil", "zipimport", "builtins"}
SYS_DANGER = {"modules", "path", "meta_path", "path_hooks"}
ATTR_FUNCS = {"getattr", "hasattr", "setattr", "delattr"}

HELP = """
房间式施工工具 · python tools/rooms.py <命令>

  init <包名> [--clean]                          给项目改名（--clean 删掉示例房间）
  new <层>/<名字> --id X --title 中文名 [--main]  新建一间房（--main 为可执行入口）
  map                                            刷新 MAP.md
  check                                          体检（只读，CI 用）
  lock [--force]                                 登记接口指纹（改完 ROOM.md 后运行）
  gate                                           提交前门禁：检查暂存区快照（+ ruff）
  test [--all] [--base <分支>] [--dry-run]       只测改动的房间和依赖它们的房间（--all 跑全部）
  hooks                                          安装 git pre-commit 钩子
  ci                                             体检 + 全量测试（+ ruff）
"""


class Fail(Exception):
    pass


# ───────────────────────── 配置与房间发现 ─────────────────────────


@dataclass
class Config:
    project: str
    package: str
    layers: list[str]
    labels: dict[str, str]
    max_doc_chars: int
    max_doc_bytes: int
    max_room_lines: int
    max_test_ratio: float = 1.0
    min_test_budget: int = 80


@dataclass
class Room:
    name: str
    layer: str
    dir: Path
    meta: dict
    meta_error: str = ""

    @property
    def rel(self) -> str:
        return self.dir.relative_to(ROOT).as_posix()

    def field(self, key: str) -> str:
        v = self.meta.get(key)
        return v.strip() if isinstance(v, str) else ""

    @property
    def id(self) -> str:
        return self.field("id")

    @property
    def title(self) -> str:
        return self.field("title") or self.name

    @property
    def tag(self) -> str:
        return f"[{self.id or '?'} {self.title}]"

    @property
    def depends(self) -> list[str]:
        d = self.meta.get("depends", [])
        return [str(x) for x in d] if isinstance(d, list) else []


@dataclass
class Workspace:
    config: Config
    rooms: list[Room]

    def by_name(self, name: str) -> Room | None:
        return next((r for r in self.rooms if r.name == name), None)

    def at(self, layer: str, name: str) -> Room | None:
        return next((r for r in self.rooms if r.layer == layer and r.name == name), None)

    def layer_index(self, layer: str) -> int:
        return self.config.layers.index(layer) if layer in self.config.layers else 10**6


def load() -> Workspace:
    path = ROOT / "pyproject.toml"
    if not path.is_file():
        raise Fail(f"找不到 {path}")
    data = tomllib.loads(path.read_text("utf-8"))
    c = data.get("tool", {}).get("rooms")
    if not c or not c.get("layers") or not c.get("package"):
        raise Fail("pyproject.toml 缺少 [tool.rooms] 的 package / layers")
    cfg = Config(
        project=data.get("project", {}).get("name", c["package"]),
        package=c["package"],
        layers=list(c["layers"]),
        labels=dict(c.get("layer_labels", {})),
        max_doc_chars=int(c.get("max_doc_chars", 600)),
        max_doc_bytes=int(c.get("max_doc_bytes", 2048)),
        max_room_lines=int(c.get("max_room_lines", 1200)),
        max_test_ratio=float(c.get("max_test_ratio", 1.0)),
        min_test_budget=int(c.get("min_test_budget", 80)),
    )
    rooms: list[Room] = []
    for layer in cfg.layers:
        ldir = ROOT / cfg.package / layer
        if not ldir.is_dir():
            continue
        for d in sorted(p for p in ldir.iterdir() if p.is_dir() and p.name != "__pycache__"):
            toml = d / "room.toml"
            if not toml.is_file():
                continue
            try:
                meta, err = tomllib.loads(toml.read_text("utf-8")), ""
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
                meta, err = {}, f"room.toml 解析失败：{e}"
            rooms.append(Room(d.name, layer, d, meta, err))
    rooms.sort(key=lambda r: (cfg.layers.index(r.layer), r.id, r.name))
    return Workspace(cfg, rooms)


# ───────────────────────── 读源码 ─────────────────────────


@dataclass
class Facts:
    lines: int = 0  # 正式代码非空行
    test_lines: int = 0  # 测试代码非空行（tests/ 与 test_*.py）
    exports: list[str] = field(default_factory=list)
    has_main: bool = False
    api: str = ""
    doc: str | None = None
    deps: set[str] = field(default_factory=set)  # 实际用到的房间名
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def doc_hash(self) -> str:
        return sha("".join((self.doc or "").split()))


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def py_files(d: Path) -> list[Path]:
    return sorted(p for p in d.rglob("*.py") if "__pycache__" not in p.parts)


def module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def parse(path: Path, facts: Facts) -> ast.Module | None:
    try:
        return ast.parse(path.read_text("utf-8-sig"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError) as e:
        facts.errors.append(f"{rel(path)} 解析失败：{e}")
        return None


def rel(p: Path) -> str:
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def read_exports(room: Room, facts: Facts) -> ast.Module | None:
    """读门面 __init__.py：拿到 __all__，并检查门面纯度。"""
    init = room.dir / "__init__.py"
    if not init.is_file():
        facts.errors.append("缺少 __init__.py（房间的对外大门）")
        return None
    tree = parse(init, facts)
    if tree is None:
        return None
    imported: list[str] = []
    found_all = False
    for i, node in enumerate(tree.body):
        if i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue  # 模块文档字符串
        if isinstance(node, ast.ImportFrom) and (node.level >= 1 or node.module == "__future__"):
            if any(a.name == "*" for a in node.names):
                facts.errors.append("__init__.py 不允许 `import *`：逐个列出导出的名字")
            if node.module != "__future__":
                imported += [a.asname or a.name for a in node.names]
            continue
        names = _all_names(node)
        if names is not None:
            facts.exports, found_all = names, True
            continue
        facts.errors.append(
            f"__init__.py 只放相对导入和 __all__，第 {node.lineno} 行发现了"
            f"{_kind(node)}：请挪进私有模块（_xxx.py）再从这里导出"
        )
    if not found_all:
        facts.errors.append("__init__.py 必须写 __all__（不导出就写 `__all__: list[str] = []`）")
    for name in facts.exports:
        if name not in imported:
            facts.errors.append(f"__all__ 里的 `{name}` 没有在 __init__.py 里导入")
    for name in imported:
        if name not in facts.exports and not name.startswith("_"):
            facts.warnings.append(f"__init__.py 导入了 `{name}` 但没写进 __all__")
    return tree


def _all_names(node: ast.stmt) -> list[str] | None:
    if isinstance(node, ast.Assign):
        targets, value = node.targets, node.value
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        targets, value = [node.target], node.value
    else:
        return None
    if not (len(targets) == 1 and isinstance(targets[0], ast.Name) and targets[0].id == "__all__"):
        return None
    if isinstance(value, (ast.List, ast.Tuple)) and all(
        isinstance(e, ast.Constant) and isinstance(e.value, str) for e in value.elts
    ):
        return [e.value for e in value.elts]
    return None


def _kind(node: ast.stmt) -> str:
    return {
        ast.FunctionDef: "函数",
        ast.AsyncFunctionDef: "函数",
        ast.ClassDef: "类",
        ast.Import: "import 语句",
        ast.ImportFrom: "绝对导入",
        ast.Assign: "赋值",
        ast.AnnAssign: "赋值",
    }.get(type(node), "其他语句")


def analyze(ws: Workspace, room: Room, exports_of: dict[str, list[str]]) -> Facts:
    """扫描一间房的全部源码：跨房引用、动态导入、行数。"""
    pkg = ws.config.package
    f = Facts()
    f.exports = exports_of.get(room.name, [])
    f.has_main = (room.dir / "__main__.py").is_file()
    for path in py_files(room.dir):
        text = path.read_text("utf-8-sig", errors="replace")
        non_blank = sum(1 for line in text.splitlines() if line.strip())
        if is_test_file(path, room.dir):
            f.test_lines += non_blank
        else:
            f.lines += non_blank
        tree = parse(path, f)
        if tree is None:
            continue
        mod = module_name(path)
        package = mod if path.name == "__init__.py" else mod.rpartition(".")[0]
        where = rel(path)
        bound: dict[str, Room] = {}  # 本文件里绑定到其他房间的名字
        sys_names = {"sys"}  # 本文件里指向 sys 模块的名字

        def classify(
            dotted: str, line: int, where: str = where
        ) -> tuple[Room | None, list[str]] | None:
            """返回 (房间, 房间之后的路径)；不是本包的模块返回 None。"""
            parts = dotted.split(".")
            if parts[0] != pkg:
                return None
            if len(parts) < 3:
                return (None, parts)
            target = ws.at(parts[1], parts[2])
            if target is None:
                f.errors.append(f"{where}:{line} 导入了不存在的房间 `{'.'.join(parts[:3])}`")
                return (None, [])
            return (target, parts[3:])

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    top = a.name.split(".")[0]
                    if top in BANNED_MODULES:
                        f.errors.append(
                            f"{where}:{node.lineno} 房间里禁止导入 {a.name}：跨房引用只能写成普通 import"
                        )
                        continue
                    if a.name == "sys" and a.asname:
                        sys_names.add(a.asname)
                    c = classify(a.name, node.lineno)
                    if c is None:
                        continue
                    target, rest = c
                    if target is None:
                        if rest:
                            f.errors.append(
                                f"{where}:{node.lineno} 不要导入整个包或整层（`{a.name}`），直接导入房间"
                            )
                        continue
                    if target is room:
                        continue
                    if rest:
                        f.errors.append(
                            f"{where}:{node.lineno} 绕过大门：`{a.name}` 是 {target.tag} 的内部模块，"
                            f"只能 `from {pkg}.{target.layer}.{target.name} import <名字>`"
                        )
                    elif a.asname is None:
                        f.errors.append(
                            f"{where}:{node.lineno} 请写成 `from {pkg}.{target.layer} import {target.name}` "
                            f"或 `from {pkg}.{target.layer}.{target.name} import <名字>`"
                        )
                    else:
                        bound[a.asname] = target
                    f.deps.add(target.name)
            elif isinstance(node, ast.ImportFrom):
                raw = "." * node.level + (node.module or "")
                try:
                    base = importlib.util.resolve_name(raw, package) if node.level else raw
                except (ImportError, ValueError):
                    f.errors.append(f"{where}:{node.lineno} 相对导入越界：`{raw}`")
                    continue
                c = classify(base, node.lineno)
                if base.split(".")[0] in BANNED_MODULES:
                    f.errors.append(
                        f"{where}:{node.lineno} 房间里禁止导入 {base}：跨房引用只能写成普通 import"
                    )
                    continue
                if base == "sys":
                    for a in node.names:
                        if a.name in SYS_DANGER or a.name == "*":
                            f.errors.append(
                                f"{where}:{node.lineno} 房间里禁止 `from sys import {a.name}`："
                                "跨房引用只能写成普通 import"
                            )
                    continue
                if c is None:
                    continue
                target, rest = c
                if target is None:
                    parts = base.split(".")
                    if len(parts) == 2:  # from pkg.layer import room
                        for a in node.names:
                            r = ws.at(parts[1], a.name)
                            if r is None:
                                f.errors.append(
                                    f"{where}:{node.lineno} 导入了不存在的房间 `{base}.{a.name}`"
                                )
                            elif r is not room:
                                bound[a.asname or a.name] = r
                                f.deps.add(r.name)
                    elif len(parts) == 1:
                        f.errors.append(
                            f"{where}:{node.lineno} 不要导入整层（`from {base} import ...`），直接导入房间"
                        )
                    continue
                if target is room:
                    continue
                if rest:
                    f.errors.append(
                        f"{where}:{node.lineno} 绕过大门：`{base}` 是 {target.tag} 的内部模块，"
                        f"只能 `from {pkg}.{target.layer}.{target.name} import <名字>`"
                    )
                else:
                    allowed = exports_of.get(target.name, [])
                    for a in node.names:
                        if a.name == "*":
                            f.errors.append(
                                f"{where}:{node.lineno} 不要 `import *`，逐个导入 {target.tag} 的接口"
                            )
                        elif a.name not in allowed:
                            f.errors.append(
                                f"{where}:{node.lineno} `{a.name}` 不是 {target.tag} 的对外接口"
                                f"（只能用它 __init__.py 里 __all__ 列出的名字）"
                            )
                f.deps.add(target.name)
            elif isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name) and fn.id in BANNED_CALLS:
                    f.errors.append(
                        f"{where}:{node.lineno} 房间里禁止 {fn.id}()：跨房引用只能写成普通 import"
                    )
                elif isinstance(fn, ast.Attribute) and fn.attr in BANNED_ATTR_CALLS:
                    f.errors.append(
                        f"{where}:{node.lineno} 房间里禁止动态导入 {fn.attr}()：跨房引用只能写成普通 import"
                    )
            elif isinstance(node, ast.Name) and node.id == "__builtins__":
                f.errors.append(f"{where}:{node.lineno} 房间里禁止碰 __builtins__")

        # 别名传递：`x = pricing` 之后 x 也算房间别名；`s = sys` 同理
        changed = True
        while changed:
            changed = False
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and isinstance(node.value, ast.Name)
                ):
                    dst, src = node.targets[0].id, node.value.id
                    if src in bound and dst not in bound:
                        bound[dst] = bound[src]
                        changed = True
                    if src in sys_names and dst not in sys_names:
                        sys_names.add(dst)
                        changed = True

        # 第二遍：通过房间别名访问的属性必须在对方 __all__ 里；sys.modules / sys.path 不准碰
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                name = node.value.id
                if name in sys_names and node.attr in SYS_DANGER:
                    f.errors.append(
                        f"{where}:{node.lineno} 房间里禁止碰 sys.{node.attr}：跨房引用只能写成普通 import"
                    )
                elif name in bound and node.attr not in exports_of.get(bound[name].name, []):
                    f.errors.append(
                        f"{where}:{node.lineno} `{name}.{node.attr}` 不是 {bound[name].tag} 的对外接口"
                    )
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ATTR_FUNCS | {"vars", "dir"}
                and node.args
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id in bound | dict.fromkeys(sys_names)
            ):
                fn, name = node.func.id, node.args[0].id
                target = bound.get(name)
                attr = node.args[1] if len(node.args) > 1 else None
                literal = isinstance(attr, ast.Constant) and isinstance(attr.value, str)
                if target is None:  # getattr(sys, ...)
                    if fn in ATTR_FUNCS and (not literal or attr.value in SYS_DANGER):
                        f.errors.append(
                            f"{where}:{node.lineno} 房间里禁止用 {fn}() 碰 sys 的导入机制"
                        )
                elif fn in ("vars", "dir") or not literal:
                    f.errors.append(
                        f"{where}:{node.lineno} 不要用 {fn}() 动态访问 {target.tag}：直接写它导出的名字"
                    )
                elif attr.value not in exports_of.get(target.name, []):
                    f.errors.append(
                        f"{where}:{node.lineno} `{attr.value}` 不是 {target.tag} 的对外接口"
                    )
    doc = room.dir / "ROOM.md"
    f.doc = doc.read_text("utf-8-sig") if doc.is_file() else None
    return f


# ───────────────────────── 接口指纹 ─────────────────────────


def api_fingerprint(
    room: Room, init_tree: ast.Module | None, exports: list[str], facts: Facts
) -> str:
    """对外接口指纹：只看导出名字的签名、公开方法和字段；函数体、文档字符串、私有成员不算。

    room.toml 的 interface 里声明的文件（比如命令行参数定义）整份计入（去掉文档字符串）。
    """
    entries = ["__all__=" + ",".join(sorted(exports))]
    interface = room.meta.get("interface", [])
    for p in interface if isinstance(interface, list) else []:
        path = (room.dir / str(p)).resolve()
        if not path.is_relative_to(room.dir.resolve()):
            facts.errors.append(f"room.toml 的 interface 里 `{p}` 指向了房间以外")
        elif not path.is_file():
            facts.errors.append(f"room.toml 的 interface 里 `{p}` 不存在")
        else:
            try:
                entries.append(f"interface {p} = {_ast_without_docs(path)}")
            except SyntaxError as e:
                facts.errors.append(f"room.toml 的 interface 里 `{p}` 语法错误：{e}")
    if not exports and (room.dir / "__main__.py").is_file() and not interface:
        facts.warnings.append(
            '可执行房间建议在 room.toml 写 interface = ["_args.py"]（定义命令行参数的文件），'
            "参数变了才会提醒更新 ROOM.md"
        )
    origin: dict[str, tuple[Path | None, str]] = {}
    if init_tree is not None:
        for node in init_tree.body:
            if isinstance(node, ast.ImportFrom) and node.level >= 1:
                for a in node.names:
                    if node.module is None:
                        origin[a.asname or a.name] = (
                            _module_file(room.dir, node.level, a.name),
                            "<module>",
                        )
                    else:
                        origin[a.asname or a.name] = (
                            _module_file(room.dir, node.level, node.module),
                            a.name,
                        )
    for name in sorted(exports):
        path, orig = origin.get(name, (None, name))
        entries.append(f"{name} = {_find_sig(room.dir, path, orig, 0)}")

    # 签名里用到的本房类型（即使没写进 __all__），字段或方法变了也算对外接口变化
    local_types = _collect_room_types(room.dir)
    seen = set(exports)
    queue = list(entries)
    while queue:
        for ident in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", queue.pop()):
            if ident in local_types and ident not in seen:
                seen.add(ident)
                tsig = local_types[ident]
                entries.append(f"type:{ident} = {tsig}")
                queue.append(tsig)
    return sha("\n".join(entries))


def _collect_room_types(room_dir: Path) -> dict[str, str]:
    types: dict[str, str] = {}
    for p in py_files(room_dir):
        if "tests" in p.relative_to(room_dir).parts:
            continue
        try:
            tree = ast.parse(p.read_text("utf-8-sig"))
        except (SyntaxError, OSError, UnicodeDecodeError):
            continue
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                types[node.name] = _class_sig(node)
            elif hasattr(ast, "TypeAlias") and isinstance(node, ast.TypeAlias):
                types[node.name.id] = ast.unparse(node)
    return types


def _ast_without_docs(path: Path) -> str:
    tree = ast.parse(path.read_text("utf-8-sig"))
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (
            isinstance(body, list)
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


def _module_file(base: Path, level: int, module: str) -> Path | None:
    d = base
    for _ in range(level - 1):
        d = d.parent
    p = d.joinpath(*module.split("."))
    if p.with_suffix(".py").is_file():
        return p.with_suffix(".py")
    if (p / "__init__.py").is_file():
        return p / "__init__.py"
    return None


def _find_sig(room_dir: Path, path: Path | None, name: str, depth: int) -> str:
    if path is None or depth > 5:
        return "?"
    if name == "<module>":
        return "module"
    try:
        tree = ast.parse(path.read_text("utf-8-sig"))
    except (SyntaxError, OSError, UnicodeDecodeError):
        return "?"
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return _fn_sig(node)
        if isinstance(node, ast.ClassDef) and node.name == name:
            return _class_sig(node)
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
        ):
            return f"{name}: {ast.unparse(node.annotation)}"
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return f"{name} = <value>"
        if hasattr(ast, "TypeAlias") and isinstance(node, ast.TypeAlias) and node.name.id == name:
            return ast.unparse(node)
        if isinstance(node, ast.ImportFrom) and node.level >= 1 and node.module:
            for a in node.names:
                if (a.asname or a.name) == name:
                    nxt = _module_file(path.parent, node.level, node.module)
                    return _find_sig(room_dir, nxt, a.name, depth + 1)
    return "?"


def _fn_sig(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    deco = "".join(f"@{ast.unparse(d)} " for d in fn.decorator_list)
    ret = f" -> {ast.unparse(fn.returns)}" if fn.returns else ""
    kw = "async def" if isinstance(fn, ast.AsyncFunctionDef) else "def"
    return f"{deco}{kw} {fn.name}({ast.unparse(fn.args)}){ret}"


def _is_public(name: str) -> bool:
    return not name.startswith("_") or (name.startswith("__") and name.endswith("__"))


def _class_sig(cls: ast.ClassDef) -> str:
    deco = "".join(f"@{ast.unparse(d)} " for d in cls.decorator_list)
    bases = ", ".join([ast.unparse(b) for b in cls.bases] + [ast.unparse(k) for k in cls.keywords])
    members = []
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_public(node.name):
            members.append(_fn_sig(node))
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and _is_public(node.target.id)
        ):
            default = " = ..." if node.value is not None else ""
            members.append(f"{node.target.id}: {ast.unparse(node.annotation)}{default}")
        elif isinstance(node, ast.Assign):
            members += [t.id for t in node.targets if isinstance(t, ast.Name) and _is_public(t.id)]
        elif isinstance(node, ast.ClassDef) and _is_public(node.name):
            members.append(_class_sig(node))
    return f"{deco}class {cls.name}({bases}) {{{'; '.join(sorted(members))}}}"


# ───────────────────────── 体检 ─────────────────────────


def analyze_all(ws: Workspace) -> list[Facts]:
    pre: dict[str, Facts] = {}
    trees: dict[str, ast.Module | None] = {}
    for r in ws.rooms:
        pre[r.name] = Facts()
        trees[r.name] = read_exports(r, pre[r.name])
    exports_of = {name: f.exports for name, f in pre.items()}
    out = []
    for r in ws.rooms:
        f = analyze(ws, r, exports_of)
        f.errors = pre[r.name].errors + f.errors
        f.warnings = pre[r.name].warnings + f.warnings
        f.api = api_fingerprint(r, trees[r.name], f.exports, f)
        out.append(f)
    return out


def check(ws: Workspace, facts: list[Facts], use_git: bool = True) -> tuple[list[str], list[str]]:
    """use_git：在真实工作区里用 git 列文件做密钥扫描（跳过已忽略的本地 .env）；暂存区快照里传 False。"""
    cfg = ws.config
    errors: list[str] = []
    warnings: list[str] = []
    lock = read_lock()
    seen_ids: dict[str, str] = {}
    seen_names: dict[str, str] = {}

    for room, f in zip(ws.rooms, facts, strict=False):
        tag = room.tag
        errors += [f"{tag} {e}" for e in f.errors]
        warnings += [f"{tag} {w}" for w in f.warnings]

        # 1. 房间护照 room.toml
        if room.meta_error:
            errors.append(f"{tag} {room.meta_error}")
            continue
        for key in ("id", "title", "summary"):
            if not room.field(key):
                errors.append(f"{tag} room.toml 的 {key} 不能为空")
        if room.id:
            if not ID_RE.match(room.id):
                errors.append(f"{tag} 房间编号 `{room.id}` 请用大写字母开头的短编号，如 C2、A1")
            if room.id in seen_ids:
                errors.append(f"{tag} 房间编号 `{room.id}` 和 {seen_ids[room.id]} 重复")
            seen_ids[room.id] = room.rel
        if not NAME_RE.match(room.name):
            errors.append(f"{tag} 房间目录名 `{room.name}` 请用小写 snake_case")
        if room.name in seen_names:
            errors.append(
                f"{tag} 房间名 `{room.name}` 和 {seen_names[room.name]} 重复（depends 按名字引用，必须全仓唯一）"
            )
        seen_names[room.name] = room.rel
        division = room.meta.get("division", {})
        for key in ("why", "owns", "not_owns"):
            v = division.get(key, "") if isinstance(division, dict) else ""
            if not (isinstance(v, str) and v.strip()):
                errors.append(
                    f"{tag} room.toml 的 division.{key} 未填写（why=为什么单独拆 / owns=负责什么 / not_owns=不负责什么）"
                )
        if PLACEHOLDER in json.dumps(room.meta, ensure_ascii=False):
            errors.append(f"{tag} room.toml 还有「{PLACEHOLDER}」，请写完")

        # 2. 速读卡 ROOM.md
        if f.doc is None:
            errors.append(f"{tag} 缺少 ROOM.md")
        else:
            chars = len("".join(f.doc.split()))
            size = len(f.doc.encode("utf-8"))
            if chars == 0:
                errors.append(f"{tag} ROOM.md 是空的")
            if chars > cfg.max_doc_chars or size > cfg.max_doc_bytes:
                errors.append(
                    f"{tag} ROOM.md 太长（{chars} 字 / {size} B，上限 {cfg.max_doc_chars} 字 / {cfg.max_doc_bytes} B），请精简成速读卡"
                )
            if PLACEHOLDER in f.doc:
                errors.append(f"{tag} ROOM.md 还是模板（含「{PLACEHOLDER}」），请写完四段")

        # 3. 连接对账：真实 import 和 room.toml 的 depends 必须一致
        declared = set(room.depends)
        for name in sorted(declared):
            if ws.by_name(name) is None:
                errors.append(f"{tag} depends 里的 `{name}` 不是已知房间")
        for name in sorted(f.deps - declared):
            errors.append(
                f"{tag} 用了 {ws.by_name(name).tag}，但 room.toml 的 depends 没写 `{name}`"
            )
        for name in sorted(declared - f.deps):
            if ws.by_name(name) is not None:
                warnings.append(f"{tag} depends 写了 `{name}` 但代码里没用到")

        # 4. 依赖方向
        mine = ws.layer_index(room.layer)
        for name in sorted(declared | f.deps):
            d = ws.by_name(name)
            if d is not None and ws.layer_index(d.layer) < mine:
                errors.append(
                    f"{tag} 反向依赖：`{room.layer}` 层不能依赖 `{d.layer}` 层的 {d.tag}（方向见 pyproject.toml 的 layers）"
                )

        # 5. 体量黄灯
        if f.lines > cfg.max_room_lines and not room.field("waive_size"):
            warnings.append(
                f"{tag} 代码已有 {f.lines} 行（> {cfg.max_room_lines}）：考虑按职责拆房；"
                f'确属高内聚可在 room.toml 写 waive_size = "理由"'
            )

        # 5b. 测试预算：测试不是保命符，只验证大门的行为
        if "test_ratio" in room.meta and not room.field("test_ratio_reason"):
            errors.append(
                f"{tag} 写了 test_ratio 就必须写 test_ratio_reason（这间房为什么需要更多测试）"
            )
        budget, ratio = test_budget(ws, room, f)
        if f.test_lines > budget:
            errors.append(
                f"{tag} 测试 {f.test_lines} 行，超出预算 {budget} 行"
                f"（正式代码 {f.lines} 行 × {ratio}，保底 {cfg.min_test_budget}）："
                "合并重复用例、删掉测私有实现的测试，只留「大门行为 + ROOM.md 里的边界」；"
                "确实需要就在 room.toml 写 test_ratio 和 test_ratio_reason"
            )

        # 6. 接口变了，速读卡必须跟上
        prev = lock.get(room.id)
        if prev is None:
            errors.append(f"{tag} 新房间还没登记：写好 ROOM.md 后运行 python tools/rooms.py lock")
        else:
            api_changed = prev["api"] != f.api
            doc_changed = prev["doc"] != f.doc_hash()
            if api_changed and not doc_changed:
                errors.append(
                    f"{tag} 对外接口变了，但 ROOM.md 没动：先更新速读卡，再运行 python tools/rooms.py lock"
                )
            elif api_changed:
                errors.append(
                    f"{tag} 对外接口和 ROOM.md 都改了：确认速读卡准确后运行 python tools/rooms.py lock"
                )
            elif doc_changed:
                warnings.append(f"{tag} ROOM.md 改了：运行 python tools/rooms.py lock 同步登记")

    # 7. 房间之间不能循环依赖
    cycle = find_cycle(ws, facts)
    if cycle:
        errors.append("循环依赖：" + " → ".join(cycle))

    for rid in lock:
        if rid not in seen_ids:
            warnings.append(
                f"{LOCK_FILE} 里的 {rid} 已不存在：运行 python tools/rooms.py lock 清理"
            )

    # 8. 不是房间的目录和散落代码
    for layer in cfg.layers:
        ldir = ROOT / cfg.package / layer
        if not ldir.is_dir():
            continue
        for p in sorted(ldir.iterdir()):
            if (
                p.is_dir()
                and p.name != "__pycache__"
                and not (p / "room.toml").is_file()
                and py_files(p)
            ):
                warnings.append(f"{rel(p)} 有代码但没有 room.toml：它不是房间，不受门禁保护")
            if p.is_file() and p.suffix == ".py" and p.name != "__init__.py":
                warnings.append(f"{rel(p)} 直接放在层目录下：代码请放进房间")

    # 9. MAP.md 必须是最新的
    have = (
        (ROOT / MAP_FILE).read_text("utf-8").replace("\r\n", "\n")
        if (ROOT / MAP_FILE).is_file()
        else ""
    )
    if render_map(ws, facts) != have:
        errors.append(f"{MAP_FILE} 过期：运行 python tools/rooms.py map，并把 {MAP_FILE} 一起提交")

    # 10. 密钥：真 Key 和密钥文件不准进仓库
    errors += scan_secrets(ROOT, use_git)
    return errors, warnings


# ───────────────────────── 密钥扫描 ─────────────────────────

_B = r"(?<![A-Za-z0-9_-])"  # 前面不能连着别的字符（比如 task-xxx 不是 Key）
SECRET_RULES = [
    ("sk- 开头的 API Key（OpenAI / Anthropic 等）", re.compile(_B + r"sk-[A-Za-z0-9_-]{20,}")),
    ("GitHub Token", re.compile(_B + r"gh[pousr]_[A-Za-z0-9]{36}(?![A-Za-z0-9])")),
    ("GitHub 细粒度 Token", re.compile(_B + r"github_pat_[A-Za-z0-9_]{22,}")),
    ("AWS Access Key", re.compile(_B + r"AKIA[0-9A-Z]{16}(?![0-9A-Z])")),
    ("Google API Key", re.compile(_B + r"AIza[0-9A-Za-z_-]{35}(?![0-9A-Za-z_-])")),
    ("Slack Token", re.compile(_B + r"xox[bpa]-[A-Za-z0-9-]{10,}")),
]
# 拆开写，免得本文件自己被当成私钥
PK_HEAD, PK_TAIL = "-" * 5 + "BEGIN", "PRIVATE KEY" + "-" * 5
PLACEHOLDERS = (
    "your",
    "example",
    "placeholder",
    "dummy",
    "xxxx",
    "fake",
    "redacted",
    "sample",
    "changeme",
)
SKIP_DIRS = {".git", "target", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}


def find_secrets(text: str) -> list[tuple[str, str]]:
    out = []
    for label, rx in SECRET_RULES:
        for m in rx.finditer(text):
            token = m.group(0)
            if not any(p in token.lower() for p in PLACEHOLDERS):
                out.append((label, token[:8] + "…"))
    if any(PK_HEAD in line and PK_TAIL in line for line in text.splitlines()):
        out.append(("私钥", "BEGIN … PRIVATE KEY"))
    return out


def forbidden_name(rel_path: str) -> bool:
    name = rel_path.rsplit("/", 1)[-1].lower()
    env_ok = {".env.example", ".env.sample", ".env.template"}
    env_file = (name == ".env" or name.startswith(".env.") or name.endswith(".env")) and (
        name not in env_ok
    )
    return (
        env_file
        or name.endswith((".pem", ".key", ".p12", ".pfx"))
        or name in {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
    )


def scan_secrets(root: Path, use_git: bool) -> list[str]:
    files = _git_files(root) if use_git else None
    if files is None:
        files = sorted(
            p
            for p in root.rglob("*")
            if p.is_file() and not SKIP_DIRS.intersection(p.relative_to(root).parts)
        )
    out = []
    for p in files:
        r = p.relative_to(root).as_posix()
        if forbidden_name(r):
            out.append(f"{r} 是密钥 / 环境变量文件，不要提交（模板请命名为 .env.example）")
            continue
        try:
            if p.stat().st_size > 1024 * 1024:
                continue
            data = p.read_bytes()
        except OSError:
            continue
        if b"\0" in data:
            continue
        for label, shown in find_secrets(data.decode("utf-8", errors="replace")):
            out.append(f"{r} 疑似包含真实{label}（{shown}），请移出仓库，改用环境变量")
    return out


def _git_files(root: Path) -> list[Path] | None:
    try:
        r = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if r.returncode != 0:
        return None
    names = {n for n in r.stdout.decode("utf-8", errors="replace").split("\0") if n}
    return sorted(p for p in (root / n for n in names) if p.is_file())


def find_cycle(ws: Workspace, facts: list[Facts]) -> list[str]:
    edges = {
        r.name: sorted((set(r.depends) | f.deps) & {x.name for x in ws.rooms})
        for r, f in zip(ws.rooms, facts, strict=False)
    }
    state: dict[str, int] = {}
    stack: list[str] = []

    def dfs(n: str) -> list[str]:
        state[n] = 1
        stack.append(n)
        for m in edges.get(n, []):
            if state.get(m) == 1:
                cyc = [*stack[stack.index(m) :], m]
                return [ws.by_name(x).id or x for x in cyc]
            if m not in state:
                found = dfs(m)
                if found:
                    return found
        stack.pop()
        state[n] = 2
        return []

    for r in ws.rooms:
        if r.name not in state:
            found = dfs(r.name)
            if found:
                return found
    return []


def read_lock() -> dict[str, dict[str, str]]:
    p = ROOT / LOCK_FILE
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text("utf-8"))
    except json.JSONDecodeError:
        return {}
    return {
        k: {"api": str(v.get("api", "")), "doc": str(v.get("doc", ""))} for k, v in data.items()
    }


def write_lock(entries: dict[str, dict[str, str]]) -> None:
    text = json.dumps(dict(sorted(entries.items())), ensure_ascii=False, indent=2) + "\n"
    (ROOT / LOCK_FILE).write_text(text, "utf-8", newline="\n")


# ───────────────────────── 地图 ─────────────────────────


def render_map(ws: Workspace, facts: list[Facts]) -> str:
    cfg = ws.config
    out = [
        f"# {cfg.project} · 房间地图",
        "",
        "> 由 `python tools/rooms.py map` 生成，不要手改。",
        "> AI 先读这里定位房间，再读该房间的 `ROOM.md` 和 `__init__.py`（= 它的全部对外接口）。",
        "",
    ]
    for layer in cfg.layers:
        out += [f"## `{layer}/` — {cfg.labels.get(layer, '')}", ""]
        rows = [(r, f) for r, f in zip(ws.rooms, facts, strict=False) if r.layer == layer]
        if not rows:
            out += [
                f"_暂无房间：`python tools/rooms.py new {layer}/<名字> --id <编号> --title <中文名>`_",
                "",
            ]
            continue
        out += [
            "| ID | 房间 | 模块 | 依赖 | 对外接口 | 一句话职责 |",
            "| :-- | :-- | :-- | :-- | :-- | :-- |",
        ]
        for r, f in rows:
            deps = (
                ", ".join(
                    f"`{ws.by_name(d).id}`"
                    for d in sorted(set(r.depends) | f.deps)
                    if ws.by_name(d)
                )
                or "-"
            )
            if f.exports:
                api = ", ".join(f"`{e}`" for e in f.exports)
            elif f.has_main:
                api = f"（可执行入口：`python -m {cfg.package}.{r.layer}.{r.name}`）"
            else:
                api = "-"
            summary = r.field("summary").replace("|", "\\|").replace("\n", " ")
            out.append(
                f"| `{r.id}` | {r.title} | `{cfg.package}.{r.layer}.{r.name}` | {deps} | {api} | {summary} |"
            )
        out.append("")
    if ws.rooms:
        out += ["## 依赖图", "", "```mermaid", "flowchart LR"]
        out += [f'    {r.id or r.name}["{r.id} {r.title}"]' for r in ws.rooms]
        for r, f in zip(ws.rooms, facts, strict=False):
            for d in sorted(set(r.depends) | f.deps):
                t = ws.by_name(d)
                if t:
                    out.append(f"    {r.id or r.name} --> {t.id or t.name}")
        out += ["```", ""]
    return "\n".join(out)


# ───────────────────────── 命令 ─────────────────────────


def cmd_map() -> None:
    ws = load()
    text = render_map(ws, analyze_all(ws))
    p = ROOT / MAP_FILE
    old = p.read_text("utf-8").replace("\r\n", "\n") if p.is_file() else ""
    if old != text:
        p.write_text(text, "utf-8", newline="\n")
        print(f"已刷新 {MAP_FILE}（{len(ws.rooms)} 间房）")
    else:
        print(f"{MAP_FILE} 已是最新")


def cmd_check(use_git: bool = True) -> None:
    t0 = time.perf_counter()
    ws = load()
    facts = analyze_all(ws)
    errors, warnings = check(ws, facts, use_git)
    print(f"=== 房间体检 · {len(ws.rooms)} 间房 ===")
    for r, f in zip(ws.rooms, facts, strict=False):
        budget, _ = test_budget(ws, r, f)
        print(
            f"  {r.id:<4} {r.title:<10} {r.rel:<28} 代码 {f.lines:>5} 行 · 测试 {f.test_lines:>4}/{budget} 行"
        )
    for e in errors:
        print(f"[阻断] {e}")
    for w in warnings:
        print(f"[黄灯] {w}")
    secs = time.perf_counter() - t0
    if errors:
        raise Fail(f"结论：未通过，{len(errors)} 处阻断")
    print(f"结论：通过（{len(warnings)} 条黄灯，{secs:.2f}s）")


def cmd_lock(force: bool) -> None:
    ws = load()
    facts = analyze_all(ws)
    old = read_lock()
    refused, entries = [], {}
    for r, f in zip(ws.rooms, facts, strict=False):
        if not r.id:
            refused.append(f"{r.rel} 缺少 room.toml 的 id")
            continue
        if f.doc is None:
            refused.append(f"{r.tag} 缺少 ROOM.md")
        elif PLACEHOLDER in f.doc:
            refused.append(f"{r.tag} 的 ROOM.md 还是模板")
        prev = old.get(r.id)
        if prev and prev["api"] != f.api and prev["doc"] == f.doc_hash() and not force:
            refused.append(
                f"{r.tag} 对外接口变了但 ROOM.md 没改。先更新速读卡；确实不影响说明时用 lock --force"
            )
        entries[r.id] = {"api": f.api, "doc": f.doc_hash()}
    if refused:
        raise Fail("没有登记：\n  - " + "\n  - ".join(refused))
    write_lock(entries)
    print(f"已登记 {len(entries)} 间房到 {LOCK_FILE}")


def cmd_gate(lint: bool = True) -> None:
    """提交前门禁：只看暂存区。MAP.md 过期时直接拦下，不替你偷偷 git add。"""
    t0 = time.perf_counter()

    def git(*args: str) -> str:
        r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)
        if r.returncode != 0:
            raise Fail(f"git {' '.join(args)} 失败（当前目录是 git 仓库吗？）：{r.stderr.strip()}")
        return r.stdout.strip()

    top, prefix = Path(git("rev-parse", "--show-toplevel")), git("rev-parse", "--show-prefix")
    snap = Path(tempfile.mkdtemp(prefix="ai-room-gate-"))
    try:
        dest = snap.as_posix().rstrip("/") + "/"
        r = subprocess.run(
            ["git", "checkout-index", "--all", "--force", f"--prefix={dest}"],
            cwd=top,
            capture_output=True,
            text=True,
            check=False,
        )
        if r.returncode != 0:
            raise Fail(f"导出暂存区失败：{r.stderr.strip()}")
        project = snap / prefix
        print("[gate] 检查暂存区快照（未暂存的改动不参与）")
        # 用快照里的 rooms.py 去检查快照：它的 ROOT 就是快照目录
        tool = project / "tools" / "rooms.py"
        if not tool.is_file():
            raise Fail("暂存区里没有 tools/rooms.py：请先 git add tools/rooms.py")
        run([sys.executable, str(tool), "check", "--no-git"], "暂存区体检没过", cwd=project)
        if lint and shutil.which("ruff"):
            run(["ruff", "check", "."], "暂存的代码 ruff check 没过", cwd=project)
            run(
                ["ruff", "format", "--check", "."],
                "暂存的代码格式不对：运行 ruff format 后重新 git add",
                cwd=project,
            )
    finally:
        shutil.rmtree(snap, ignore_errors=True)
    print(f"[gate] 通过（{time.perf_counter() - t0:.2f}s）")


def cmd_hooks() -> None:
    hooks = ROOT / ".githooks"
    hooks.mkdir(exist_ok=True)
    hook = hooks / "pre-commit"
    hook.write_text(
        "#!/bin/sh\n# 由 python tools/rooms.py hooks 安装：提交前检查暂存区。\n"
        "if command -v python >/dev/null 2>&1; then PY=python; else PY=python3; fi\n"
        'exec "$PY" tools/rooms.py gate\n',
        "utf-8",
        newline="\n",
    )
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    r = subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=ROOT, check=False)
    if r.returncode != 0:
        raise Fail("git config 失败：请确认当前目录是 git 仓库（先 git init）")
    print("已启用 .githooks/pre-commit（core.hooksPath = .githooks）")


def cmd_ci() -> None:
    cmd_check()
    if shutil.which("ruff"):
        run(["ruff", "check", "."], "ruff check 没过")
        run(["ruff", "format", "--check", "."], "格式不对：运行 ruff format")
    else:
        print("[ci] 没装 ruff，跳过 lint（pip install ruff 或 uv tool install ruff）")
    pkg = load().config.package
    run(
        [sys.executable, "-m", "unittest", "discover", "-s", pkg, "-t", ".", "-p", "test_*.py"],
        "测试没过",
    )
    if (ROOT / "tools" / "test_rooms.py").is_file():
        run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tools", "-p", "test_*.py"],
            "施工工具自己的回归测试没过",
        )


def run(cmd: list[str], msg: str, cwd: Path = ROOT) -> None:
    if subprocess.run(cmd, cwd=cwd, check=False).returncode != 0:
        raise Fail(msg)


# ───────────────────────── 只测受影响的房间 ─────────────────────────


def changed_files(base: str | None) -> list[str] | None:
    """相对项目根目录的改动文件：工作区 + 暂存区相对 HEAD，加上未跟踪文件；
    base 给了就再加上 base...HEAD 的提交差异。拿不到（不是 git 仓库、还没有提交）时返回 None。"""

    def git(*args: str) -> list[str] | None:
        r = subprocess.run(
            ["git", "-c", "core.quotepath=false", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if r.returncode != 0:
            return None
        return [line.strip() for line in r.stdout.splitlines() if line.strip()]

    files = git("diff", "--name-only", "--relative", "HEAD")
    others = git("ls-files", "--others", "--exclude-standard")
    if files is None or others is None:
        return None
    files += others
    if base:
        extra = git("diff", "--name-only", "--relative", f"{base}...HEAD")
        if extra is None:
            return None
        files += extra
    return sorted(set(files))


def test_plan(
    ws: Workspace, facts: list[Facts], changed: list[str]
) -> tuple[str, list[Room], bool]:
    """返回 (跑全部的原因或空串, 要测的房间, 是否测 tools/)。"""
    hit: set[str] = set()
    tools = False
    for p in changed:
        if p == "pyproject.toml":
            return (f"根配置 {p} 变了", [], False)
        if p.startswith("tools/"):
            tools = True
            continue
        for r in ws.rooms:
            if p.startswith(r.rel + "/"):
                hit.add(r.name)
    dependents: dict[str, set[str]] = {}
    for r, f in zip(ws.rooms, facts, strict=True):
        for d in set(r.depends) | f.deps:
            dependents.setdefault(d, set()).add(r.name)
    todo = list(hit)
    while todo:
        for d in dependents.get(todo.pop(), ()):
            if d not in hit:
                hit.add(d)
                todo.append(d)
    return ("", [r for r in ws.rooms if r.name in hit], tools)


def cmd_test(args: list[str]) -> None:
    """只测受影响的房间：本地和 AI 默认用这个；全量测试交给 --all 和 CI。"""
    base = args[args.index("--base") + 1] if "--base" in args[:-1] else None
    ws = load()
    facts = analyze_all(ws)
    if "--all" in args:
        why, rooms, tools = "指定了 --all", [], False
    else:
        changed = changed_files(base)
        if changed is None:
            why, rooms, tools = "拿不到 git 改动（不是 git 仓库或还没有提交）", [], False
        else:
            why, rooms, tools = test_plan(ws, facts, changed)
    unittest = [sys.executable, "-m", "unittest", "discover", "-t", ".", "-p", "test_*.py", "-s"]
    cmds: list[list[str]] = []
    if why:
        print(f"[test] 跑全部：{why}")
        cmds.append([*unittest, ws.config.package])
        tools = (ROOT / "tools" / "test_rooms.py").is_file()
    elif not rooms and not tools:
        print("[test] 改动没有涉及任何房间或 tools/，不用跑测试")
        return
    else:
        print("[test] 将测试：" + " ".join([r.id for r in rooms] + (["tools"] if tools else [])))
        cmds += [[*unittest, r.rel] for r in rooms]
    if tools:
        cmds.append(
            [sys.executable, "-m", "unittest", "discover", "-s", "tools", "-p", "test_*.py"]
        )
    for c in cmds:
        print("[test] " + " ".join(c[1:]))
    if "--dry-run" in args:
        return
    for c in cmds:
        run(c, "测试没过")


def is_test_file(path: Path, room_dir: Path) -> bool:
    return "tests" in path.relative_to(room_dir).parts or path.name.startswith("test_")


def test_budget(ws: Workspace, room: Room, f: Facts) -> tuple[int, float]:
    """这间房的测试预算（行）和倍数。"""
    ratio = float(room.meta.get("test_ratio", ws.config.max_test_ratio))
    return max(ws.config.min_test_budget, math.ceil(f.lines * ratio)), ratio


# ───────────────────────── 脚手架 ─────────────────────────

ROOM_TOML = """id = "{id}"
title = "{title}"
summary = "{summary}"
depends = []  # 用到的其他房间（目录名），必须和代码里的 import 一致{extra}

[division]
why = "{P}：为什么要单独拆成一间房"
owns = "{P}：这间房负责什么"
not_owns = "{P}：哪些事归相邻房间"
"""

INIT_LIB = '''"""{id} {title} · 对外大门：只放相对导入和 __all__。"""

from ._impl import run

__all__ = ["run"]
'''

IMPL = '''"""{id} {title} · 内部实现。"""


def run() -> str:
    """本房的对外能力（换成真正的函数和类）。"""
    raise NotImplementedError("{id} {title}：还没实现")
'''

TEST_LIB = '''"""只通过公开接口测试 {id}。"""

import unittest

from {module} import run


class PublicApiTest(unittest.TestCase):
    def test_run_is_reachable(self) -> None:
        with self.assertRaises(NotImplementedError):
            run()
'''

INIT_MAIN = '''"""{id} {title} · 可执行房间，不对外导出接口。运行：python -m {module}"""

__all__: list[str] = []
'''

MAIN = '''"""{id} {title} · 可执行入口：解析输入 ──▶ 调用其他房间 ──▶ 输出。"""


def main() -> int:
    print("{id} {title}：还没实现")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

TEST_MAIN = '''"""{id} 的测试：房间自己的私有模块可以直接测。"""

import unittest

from {module}.__main__ import main


class MainTest(unittest.TestCase):
    def test_main_runs(self) -> None:
        self.assertEqual(main(), 0)
'''

ROOM_MD = """# {id} {title}

<!-- {P}：按下面四段写完，然后删掉这一行 -->

**一句话职责**：

**流程**：输入 ──▶ 处理 ──▶ 输出

**例子**：拿本项目的真实数据走一遍。

**边界与雷区**：出错或遇到边界值时会怎样。
"""


def cmd_new(args: list[str]) -> None:
    usage = "用法：python tools/rooms.py new <层>/<名字> --id <编号> --title <中文名> [--summary <一句话>] [--main]"
    spec = rid = title = summary = None
    main = False
    it = iter(args)
    for a in it:
        if a == "--id":
            rid = next(it, None)
        elif a == "--title":
            title = next(it, None)
        elif a == "--summary":
            summary = next(it, None)
        elif a == "--main":
            main = True
        elif not a.startswith("--") and spec is None:
            spec = a
        else:
            raise Fail(f"看不懂的参数：{a}\n{usage}")
    if not (spec and rid and title and "/" in spec):
        raise Fail(usage)
    layer, name = spec.split("/", 1)
    summary = summary or f"{PLACEHOLDER}：一句话说明本房负责什么。"
    ws = load()
    cfg = ws.config
    if layer not in cfg.layers:
        raise Fail(
            f"层 `{layer}` 不在 pyproject.toml 的 layers 里（现有：{', '.join(cfg.layers)}）"
        )
    if not NAME_RE.match(name) or name in ("tests", "test"):
        raise Fail(f"房间名 `{name}` 不合适：用小写字母开头的 snake_case")
    if ws.by_name(name):
        raise Fail(f"已经有叫 `{name}` 的房间了（房间名全仓唯一）")
    if not ID_RE.match(rid):
        raise Fail(f"房间编号 `{rid}` 请用大写字母开头的短编号，如 C2、A1")
    if any(r.id == rid for r in ws.rooms):
        raise Fail(f"房间编号 `{rid}` 已被使用")
    ldir = ROOT / cfg.package / layer
    d = ldir / name
    if d.exists():
        raise Fail(f"{rel(d)} 已存在")

    module = f"{cfg.package}.{layer}.{name}"

    def esc(s):
        return s.replace("\\", "\\\\").replace('"', '\\"')

    def fill(t, toml=False):
        extra = (
            '\ninterface = ["__main__.py"]  # 可执行房间的对外接口（拆出参数文件后改成 ["_args.py"]）'
            if (toml and main)
            else ""
        )
        return t.format(
            id=rid,
            title=esc(title) if toml else title,
            summary=esc(summary) if toml else summary,
            module=module,
            P=PLACEHOLDER,
            extra=extra,
        )

    for p in (ROOT / cfg.package, ldir):
        p.mkdir(parents=True, exist_ok=True)
        if not (p / "__init__.py").exists():
            (p / "__init__.py").write_text("", "utf-8")
    (d / "tests").mkdir(parents=True)
    files = {
        "room.toml": fill(ROOM_TOML, toml=True),
        "ROOM.md": fill(ROOM_MD),
        "tests/__init__.py": "",
    }
    if main:
        files |= {
            "__init__.py": fill(INIT_MAIN),
            "__main__.py": fill(MAIN),
            "tests/test_main.py": fill(TEST_MAIN),
        }
    else:
        files |= {
            "__init__.py": fill(INIT_LIB),
            "_impl.py": fill(IMPL),
            "tests/test_api.py": fill(TEST_LIB),
        }
    for relp, body in files.items():
        (d / relp).write_text(body, "utf-8", newline="\n")
    cmd_map()
    shown = rel(d)
    print(f"已创建 {rid} {title}（{shown}）。接下来：")
    print(
        f"  1. 写 {shown}/room.toml 的 summary 和 division，写 {shown}/ROOM.md（删掉「{PLACEHOLDER}」）"
    )
    print("  2. 写实现；要用别的房间：`from <包>.<层> import <房间>` 并把房间名加进 depends")
    print("  3. python tools/rooms.py lock   # 登记接口指纹")
    print("  4. python tools/rooms.py check")


def cmd_init(args: list[str]) -> None:
    usage = "用法：python tools/rooms.py init <包名> [--clean]   （--clean 会删掉示例房间 C1、A1）"
    names = [a for a in args if not a.startswith("--")]
    clean = "--clean" in args
    if len(names) != 1 or not names[0].isidentifier() or not NAME_RE.match(names[0]):
        raise Fail(usage)
    new = names[0]
    cfg = load().config
    old = cfg.package
    if new != old:
        if (ROOT / new).exists():
            raise Fail(f"{new}/ 已存在")
        (ROOT / old).rename(ROOT / new)
        pat = re.compile(rf"\b{re.escape(old)}(?=\.|\b)")
        for p in py_files(ROOT / new):
            text = p.read_text("utf-8")
            new_text = pat.sub(new, text)
            if new_text != text:
                p.write_text(new_text, "utf-8", newline="\n")
        pp = ROOT / "pyproject.toml"
        pp.write_text(_rename_pyproject(pp.read_text("utf-8"), new), "utf-8", newline="\n")
    if clean:
        for d in ("core/pricing", "app/cli"):
            p = ROOT / new / d
            if p.exists():
                shutil.rmtree(p)
        (ROOT / LOCK_FILE).unlink(missing_ok=True)
    cmd_map()
    print(f"项目包名已改为 `{new}`{'，示例房间已删除' if clean else ''}。")
    print("下一步：python tools/rooms.py new core/<名字> --id C1 --title <中文名>")


def _rename_pyproject(text: str, new: str) -> str:
    section = ""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s
        elif section == "[project]":
            line = re.sub(r'^(\s*name\s*=\s*)["\'][^"\']*["\']', rf'\1"{new}"', line)
        elif section == "[tool.rooms]":
            line = re.sub(r'^(\s*package\s*=\s*)["\'][^"\']*["\']', rf'\1"{new}"', line)
        out.append(line)
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    cmd, rest = (argv[0], argv[1:]) if argv else ("", [])
    try:
        if cmd == "init":
            cmd_init(rest)
        elif cmd == "new":
            cmd_new(rest)
        elif cmd == "map":
            cmd_map()
        elif cmd == "check":
            cmd_check(use_git="--no-git" not in rest)
        elif cmd == "lock":
            cmd_lock("--force" in rest)
        elif cmd == "test":
            cmd_test(rest)
        elif cmd == "gate":
            cmd_gate(lint="--no-lint" not in rest)
        elif cmd == "hooks":
            cmd_hooks()
        elif cmd == "ci":
            cmd_ci()
        else:
            print(HELP.strip())
    except Fail as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    raise SystemExit(main(sys.argv[1:]))

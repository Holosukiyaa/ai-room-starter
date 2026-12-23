"""命令行参数定义。room.toml 把这个文件声明为本房的对外接口：参数一变就要求同步 ROOM.md。"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Args:
    amounts: list[float]
    discount: float


def parse(argv: Sequence[str]) -> Args:
    """解析命令行；金额或折扣不是数字时抛 ValueError。"""
    parser = argparse.ArgumentParser(prog="python -m myapp.app.cli", exit_on_error=False)
    parser.add_argument("amounts", nargs="+", help="金额，可以给多个")
    parser.add_argument("-d", "--discount", default="1.0", help="折扣率 (0, 1]，默认 1.0")
    ns = parser.parse_args(list(argv))
    return Args([_number(a, "金额") for a in ns.amounts], _number(ns.discount, "折扣"))


def _number(text: str, what: str) -> float:
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"{what}不是数字：{text}") from None

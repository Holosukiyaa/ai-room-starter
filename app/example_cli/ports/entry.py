"""A1 示例命令行入口 · 跨房装配门面（跨房调用一律收口在 ports/）。"""
from __future__ import annotations

from typing import Sequence

from core.example_calc.ports.entry import calc_total
from ..code.impl import format_receipt


def run_quote(amounts: Sequence[float], discount: float = 1.0) -> str:
    """对外入口：将 C1 的纯计算能力注入本房内部渲染逻辑。"""
    return format_receipt(amounts=amounts, discount=discount, calculator=calc_total)


__all__ = ["run_quote"]

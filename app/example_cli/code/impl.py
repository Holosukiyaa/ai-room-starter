"""A1 示例命令行入口 · 纯内部实现（通过参数注入依赖，严禁直接 import 其他房间）。"""
from __future__ import annotations

from typing import Callable, Sequence


def format_receipt(
    amounts: Sequence[float],
    discount: float,
    calculator: Callable[[Sequence[float], float], float],
) -> str:
    """将金额明细与注入的计算结果格式化为单行摘要。"""
    final_price = calculator(amounts, discount)
    return f"共 {len(amounts)} 项，折扣 {discount:.2f}，折后合计：{final_price:.2f}"

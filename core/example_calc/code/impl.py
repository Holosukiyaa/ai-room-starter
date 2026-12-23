"""C1 示例计算器 · 纯内部实现（严禁跨房 import）。"""
from __future__ import annotations

from typing import Sequence


def calc_total(amounts: Sequence[float], discount: float = 1.0) -> float:
    """计算折后总价，拒绝负数金额或非法折扣率。"""
    if not (0.0 < discount <= 1.0):
        raise ValueError(f"折扣率必须在 (0, 1] 范围内，当前为 {discount}")
    total = 0.0
    for item in amounts:
        if item < 0:
            raise ValueError(f"金额不能为负数：{item}")
        total += float(item)
    return round(total * discount, 2)

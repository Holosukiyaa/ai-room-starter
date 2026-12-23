from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from ._errors import PricingError


@dataclass(frozen=True)
class Discount:
    """折扣率，取值 (0, 1]，1.0 表示不打折。创建时就校验，拿到实例就一定合法。"""

    rate: float = 1.0

    def __post_init__(self) -> None:
        if not (0.0 < self.rate <= 1.0):  # NaN 也会落到这里
            raise PricingError(f"折扣率必须在 (0, 1] 内，收到 {self.rate}")


def total(amounts: Iterable[float], discount: Discount = Discount()) -> float:
    """汇总金额并打折，结果保留两位小数。"""
    subtotal = 0.0
    for amount in amounts:
        if not math.isfinite(amount) or amount < 0:
            raise PricingError(f"金额必须是非负数，收到 {amount}")
        subtotal += amount
    return round(subtotal * discount.rate, 2)

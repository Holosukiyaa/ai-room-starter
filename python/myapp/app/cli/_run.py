"""解析参数 ──▶ 调 C1 计价 ──▶ 排版。"""

from __future__ import annotations

from collections.abc import Sequence

from myapp.core.pricing import Discount, total

from ._args import parse


def run(argv: Sequence[str]) -> str:
    """把命令行参数变成一行结算摘要；输入不合法时抛 ValueError（含 C1 的 PricingError）。"""
    args = parse(argv)
    discount = Discount(args.discount)
    return _receipt(len(args.amounts), discount.rate, total(args.amounts, discount))


def _receipt(count: int, rate: float, amount: float) -> str:
    return f"共 {count} 项，折扣 {rate:.2f}，折后合计：{amount:.2f}"

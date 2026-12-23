"""解析参数 ──▶ 调 C1 计价 ──▶ 排版。"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from myapp.core.pricing import Discount, total


def run(argv: Sequence[str]) -> str:
    """把命令行参数变成一行结算摘要；输入不合法时抛 ValueError（含 C1 的 PricingError）。"""
    parser = argparse.ArgumentParser(prog="python -m myapp.app.cli", exit_on_error=False)
    parser.add_argument("amounts", nargs="+", help="金额，可以给多个")
    parser.add_argument("-d", "--discount", default="1.0", help="折扣率 (0, 1]，默认 1.0")
    args = parser.parse_args(list(argv))
    amounts = [_number(a, "金额") for a in args.amounts]
    discount = Discount(_number(args.discount, "折扣"))
    return _receipt(len(amounts), discount.rate, total(amounts, discount))


def _number(text: str, what: str) -> float:
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"{what}不是数字：{text}") from None


def _receipt(count: int, rate: float, amount: float) -> str:
    return f"共 {count} 项，折扣 {rate:.2f}，折后合计：{amount:.2f}"

"""只通过公开接口测试 C1。"""

import math
import unittest

from myapp.core.pricing import Discount, PricingError, total


class PublicApiTest(unittest.TestCase):
    def test_discount_applies(self) -> None:
        self.assertEqual(total([10.0, 20.5], Discount(0.8)), 24.4)

    def test_empty_list_is_zero(self) -> None:
        self.assertEqual(total([]), 0.0)

    def test_negative_amount_is_rejected(self) -> None:
        with self.assertRaises(PricingError):
            total([-1.0])

    def test_bad_discount_is_rejected(self) -> None:
        for rate in (0.0, 1.5, math.nan):
            with self.assertRaises(PricingError):
                Discount(rate)


if __name__ == "__main__":
    unittest.main()

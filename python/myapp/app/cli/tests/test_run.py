"""A1 的测试：房间自己的私有模块可以直接测。"""

import unittest

from myapp.app.cli._run import run


class RunTest(unittest.TestCase):
    def test_happy_path(self) -> None:
        self.assertIn("135.00", run(["100", "50", "--discount", "0.9"]))

    def test_bad_discount_is_reported(self) -> None:
        with self.assertRaisesRegex(ValueError, "折扣率"):
            run(["100", "-d", "2"])

    def test_non_number(self) -> None:
        with self.assertRaisesRegex(ValueError, "金额不是数字"):
            run(["abc"])


if __name__ == "__main__":
    unittest.main()

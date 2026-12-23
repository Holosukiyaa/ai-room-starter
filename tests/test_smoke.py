"""极速冒烟测试：验证两间示例房通过 ports/ 协作正常。"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.example_cli.ports.entry import run_quote  # noqa: E402
from core.example_calc.ports.entry import calc_total  # noqa: E402


class SmokeTest(unittest.TestCase):
    def test_calc_total_ok(self) -> None:
        self.assertEqual(calc_total([10.0, 20.5], discount=0.8), 24.4)

    def test_calc_total_rejects_negative(self) -> None:
        with self.assertRaises(ValueError):
            calc_total([-1.0])

    def test_cli_entry_calls_calc_port(self) -> None:
        text = run_quote([100.0, 50.0], discount=0.9)
        self.assertIn("135.00", text)


if __name__ == "__main__":
    unittest.main()

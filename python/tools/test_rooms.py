"""回归测试：把模板复制到临时目录，故意违规，确认门禁拦得住（每条对应一个修过的漏洞）。

运行：python -m unittest discover -s tools -p "test_*.py"（python tools/rooms.py ci 会自动跑）
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1]
IGNORE = shutil.ignore_patterns(".git", "__pycache__", ".ruff_cache", ".venv", "*.pyc")
CLI = "myapp/app/cli/_run.py"
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}


class Sandbox:
    def __init__(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="ai-room-test-")
        self.dir = Path(self.tmp) / "proj"
        shutil.copytree(TEMPLATE, self.dir, ignore=IGNORE)

    def close(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def read(self, rel: str) -> str:
        return (self.dir / rel).read_text("utf-8")

    def write(self, rel: str, text: str) -> None:
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, "utf-8", newline="\n")

    def append(self, rel: str, text: str) -> None:
        self.write(rel, self.read(rel) + text)

    def replace(self, rel: str, old: str, new: str) -> None:
        text = self.read(rel)
        assert old in text, f"{rel} 里没有 {old}"
        self.write(rel, text.replace(old, new))

    def rooms(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.dir / "tools" / "rooms.py"), *args],
            cwd=self.dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=ENV,
            check=False,
        )

    def check(self, *extra: str) -> str:
        r = self.rooms("check", "--no-git", *extra)
        return r.stdout + r.stderr

    def git(self, *args: str) -> None:
        r = subprocess.run(
            [
                "git",
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@t",
                "-c",
                "core.autocrlf=false",
                *args,
            ],
            cwd=self.dir,
            capture_output=True,
            check=False,
        )
        assert r.returncode == 0, r.stderr

    def git_repo(self) -> None:
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")

    def gate(self) -> subprocess.CompletedProcess[str]:
        return self.rooms("gate", "--no-lint")


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.s = Sandbox()
        self.addCleanup(self.s.close)

    def assertBlocked(self, needle: str) -> None:
        out = self.s.check()
        self.assertIn("未通过", out)
        self.assertIn(needle, out)

    def assertPasses(self) -> None:
        out = self.s.check()
        self.assertIn("结论：通过", out, out)


class CleanTemplate(Base):
    def test_clean_template_passes(self) -> None:
        self.assertPasses()


class BoundaryBypasses(Base):
    """6. Python 版的绕过口：动态导入、getattr、别名、sys 别名。"""

    def test_deep_import_is_blocked(self) -> None:
        self.s.append(CLI, "\nfrom myapp.core.pricing._calc import total as _t\n")
        self.assertBlocked("绕过大门")

    def test_import_module_imported_by_name_is_blocked(self) -> None:
        self.s.append(
            CLI,
            "\nfrom importlib import import_module as _im\n_x = _im('myapp.core.pricing._calc')\n",
        )
        self.assertBlocked("禁止导入 importlib")

    def test_importlib_util_and_runpy_are_blocked(self) -> None:
        self.s.append(CLI, "\nimport importlib.util\nimport runpy\n")
        out = self.s.check()
        self.assertIn("禁止导入 importlib.util", out)
        self.assertIn("禁止导入 runpy", out)

    def test_getattr_on_room_is_blocked(self) -> None:
        self.s.append(CLI, "\nfrom myapp.core import pricing as _p\n_y = getattr(_p, '_calc')\n")
        self.assertBlocked("`_calc` 不是 [C1 计价规则] 的对外接口")

    def test_getattr_with_variable_name_is_blocked(self) -> None:
        self.s.append(
            CLI, "\nfrom myapp.core import pricing as _p\n_n = 'total'\n_y = getattr(_p, _n)\n"
        )
        self.assertBlocked("不要用 getattr() 动态访问")

    def test_getattr_exported_literal_is_fine(self) -> None:
        self.s.append(CLI, "\nfrom myapp.core import pricing as _p\n_y = getattr(_p, 'total')\n")
        self.assertPasses()

    def test_alias_assignment_is_tracked(self) -> None:
        self.s.append(CLI, "\nfrom myapp.core import pricing as _p\n_q = _p\n_z = _q._calc\n")
        self.assertBlocked("`_q._calc` 不是 [C1 计价规则] 的对外接口")

    def test_sys_alias_and_from_sys_are_blocked(self) -> None:
        self.s.append(CLI, "\nimport sys as _s\n_m = _s.modules\nfrom sys import path as _sp\n")
        out = self.s.check()
        self.assertIn("禁止碰 sys.modules", out)
        self.assertIn("禁止 `from sys import path`", out)

    def test_plain_sys_argv_is_fine(self) -> None:
        self.s.append(CLI, "\nimport sys\n_a = sys.argv\n")
        self.assertPasses()


class Fingerprint(Base):
    """3. 接口指纹：没导出的不算；可执行房间的命令行参数要算。"""

    def test_unexported_public_helper_needs_no_doc_update(self) -> None:
        self.s.append(
            "myapp/core/pricing/_calc.py",
            '\n\ndef helper(a: int) -> int:\n    """内部工具。"""\n    return a\n',
        )
        self.assertPasses()

    def test_exported_signature_change_needs_doc_update(self) -> None:
        self.s.replace("myapp/core/pricing/_calc.py", ") -> float:", ") -> float | None:")
        self.assertBlocked("[C1 计价规则] 对外接口变了")

    def test_types_reachable_from_signatures_count(self) -> None:
        # Receipt 没放进 __all__，但导出函数返回了它：它的公开字段变了也算对外接口变化
        self.s.append(
            "myapp/core/pricing/_calc.py",
            "\n\nclass Receipt:\n    amount: float\n\n\ndef quote() -> Receipt:\n    return Receipt()\n",
        )
        self.s.replace(
            "myapp/core/pricing/__init__.py",
            "from ._calc import Discount, total",
            "from ._calc import Discount, quote, total",
        )
        self.s.replace(
            "myapp/core/pricing/__init__.py",
            '__all__ = ["Discount", "PricingError", "total"]',
            '__all__ = ["Discount", "PricingError", "quote", "total"]',
        )
        self.assertEqual(self.s.rooms("lock", "--force").returncode, 0)
        self.assertEqual(self.s.rooms("map").returncode, 0)
        self.assertPasses()
        self.s.replace("myapp/core/pricing/_calc.py", "amount: float", "amount: int")
        self.assertBlocked("[C1 计价规则] 对外接口变了")

    def test_bin_room_cli_change_needs_doc_update(self) -> None:
        self.s.replace("myapp/app/cli/_args.py", '"--discount"', '"--rate"')
        self.assertBlocked("[A1 命令行入口] 对外接口变了")

    def test_interface_docstring_change_is_fine(self) -> None:
        self.s.replace("myapp/app/cli/_args.py", "解析命令行；", "解析命令行参数；")
        self.assertPasses()


class Layers(Base):
    """4. 测试代码里的反向依赖同样要拦（Python 版没有 dev-dependencies，tests/ 和代码一视同仁）。"""

    def test_reverse_dependency_from_tests_is_blocked(self) -> None:
        r = self.s.rooms("new", "app/web", "--id", "A2", "--title", "网页")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.s.append(
            "myapp/core/pricing/tests/test_api.py", "\nfrom myapp.app.web import run as _r\n"
        )
        self.s.replace("myapp/core/pricing/room.toml", "depends = []", 'depends = ["web"]')
        self.assertBlocked("反向依赖")


class Gate(Base):
    """2. 门禁只看暂存区，不偷偷 git add。"""

    def test_gate_checks_staged_snapshot_not_worktree(self) -> None:
        self.s.git_repo()
        self.assertEqual(self.s.gate().returncode, 0)
        self.s.append(CLI, "\nfrom myapp.core.pricing._calc import total as _t\n")
        r = self.s.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)  # 没暂存：不影响这次提交
        self.s.git("add", CLI)
        self.assertNotEqual(self.s.gate().returncode, 0)

    def test_gate_blocks_stale_map_without_auto_staging(self) -> None:
        self.s.git_repo()
        self.s.replace("myapp/core/pricing/room.toml", "纯函数，不碰 IO。", "纯函数。")
        self.s.git("add", "-A")
        r = self.s.gate()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("MAP.md 过期", r.stdout + r.stderr)
        staged = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            cwd=self.s.dir,
            capture_output=True,
            text=True,
        )
        self.assertNotIn("MAP.md", staged.stdout)


class Secrets(Base):
    """5. 密钥扫描。"""

    def test_staged_secret_is_blocked(self) -> None:
        self.s.git_repo()
        self.s.write("notes.txt", "OPENAI_API_KEY=sk-" + "Zq9Xw2Lm4Np6Rt8V" * 2 + "\n")
        self.s.git("add", "notes.txt")
        r = self.s.gate()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("疑似包含真实", r.stdout + r.stderr)

    def test_staged_env_file_is_blocked(self) -> None:
        self.s.git_repo()
        self.s.write(".env", "TOKEN=abc\n")
        self.s.git("add", "-f", ".env")
        self.assertNotEqual(self.s.gate().returncode, 0)

    def test_placeholder_key_is_fine(self) -> None:
        self.s.git_repo()
        self.s.write(".env.example", "OPENAI_API_KEY=sk-your-key-goes-here-0000\n")
        self.s.git("add", ".env.example")
        r = self.s.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_ignored_local_env_is_fine_in_worktree_check(self) -> None:
        self.s.git_repo()
        self.s.write(".env", "OPENAI_API_KEY=sk-" + "Zq9Xw2Lm4Np6Rt8V" * 2 + "\n")
        r = self.s.rooms("check")  # 用 git 列文件：.env 被 .gitignore 忽略
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_other_key_formats(self) -> None:
        sys.path.insert(0, str(TEMPLATE / "tools"))
        try:
            import rooms
        finally:
            sys.path.pop(0)
        self.assertEqual(len(rooms.find_secrets("ghp_" + "a1B2c3D4e5F6" * 3)), 1)
        self.assertEqual(len(rooms.find_secrets("AKIA" + "ABCD2345EFGH6789")), 1)
        pk = "-----" + "BEGIN RSA PRIVATE KEY" + "-----"  # 拆开写，免得本文件被当成私钥
        self.assertEqual(len(rooms.find_secrets(pk)), 1)
        self.assertEqual(rooms.find_secrets("task-0123456789abcdefghijklmn"), [])


class Scaffold(Base):
    def test_init_clean_then_new(self) -> None:
        self.assertEqual(self.s.rooms("init", "shop", "--clean").returncode, 0)
        r = self.s.rooms("new", "core/auth", "--id", "C1", "--title", "认证")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.s.dir / "shop" / "core" / "auth" / "__init__.py").is_file())


def many_tests(n: int) -> str:
    body = "".join(
        f"    def test_{i}(self) -> None:\n        self.assertEqual(1 + 1, 2)\n\n" for i in range(n)
    )
    return f"\n\nclass Bloat(unittest.TestCase):\n{body}"


class TestBudget(Base):
    """6. 测试预算：测试不是保命符。"""

    TESTS = "myapp/core/pricing/tests/test_api.py"

    def test_test_bloat_is_blocked(self) -> None:
        self.s.append(self.TESTS, many_tests(40))
        self.assertBlocked("超出预算")

    def test_test_named_files_outside_tests_dir_count(self) -> None:
        self.s.write("myapp/core/pricing/test_extra.py", "import unittest\n" + many_tests(40))
        self.assertBlocked("超出预算")

    def test_test_ratio_needs_reason(self) -> None:
        self.s.append(self.TESTS, many_tests(40))
        self.s.replace(
            "myapp/core/pricing/room.toml", "depends = []", "depends = []\ntest_ratio = 5.0"
        )
        out = self.s.check()
        self.assertIn("test_ratio_reason", out)
        self.assertNotIn("超出预算", out)
        self.s.replace(
            "myapp/core/pricing/room.toml",
            "test_ratio = 5.0",
            'test_ratio = 5.0\ntest_ratio_reason = "计价规则组合多，需要穷举"',
        )
        self.assertPasses()


class AffectedTests(Base):
    """7. 只测受影响的房间。"""

    def plan(self) -> str:
        r = self.s.rooms("test", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.splitlines()[0]

    def setUp(self) -> None:
        super().setUp()
        self.s.git_repo()

    def test_core_change_also_tests_dependents(self) -> None:
        self.s.append("myapp/core/pricing/_calc.py", "\n")
        self.assertEqual(self.plan(), "[test] 将测试：A1 C1")

    def test_app_change_tests_only_itself(self) -> None:
        self.s.append("myapp/app/cli/_run.py", "\n")
        self.assertEqual(self.plan(), "[test] 将测试：A1")

    def test_docs_change_runs_nothing(self) -> None:
        self.s.append("README.md", "\n")
        self.assertIn("不用跑测试", self.plan())

    def test_root_config_change_runs_all(self) -> None:
        self.s.append("pyproject.toml", "\n")
        self.assertIn("跑全部", self.plan())

    def test_tools_change_runs_tool_tests(self) -> None:
        self.s.append("tools/rooms.py", "\n")
        self.assertEqual(self.plan(), "[test] 将测试：tools")


if __name__ == "__main__":
    unittest.main()

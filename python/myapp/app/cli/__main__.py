"""A1 命令行入口 · python -m myapp.app.cli 100 50 --discount 0.9"""

import sys

from ._run import run


def main() -> int:
    try:
        print(run(sys.argv[1:]))
    except ValueError as err:
        print(f"错误：{err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

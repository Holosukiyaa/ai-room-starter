# AI-Room PY — Python 房间式开发骨架

从零开一个让 AI 好接手的 Python 项目：每个功能是一间「房间」，房间之间只能走大门，AI 两跳就能定位到要改的代码。

**零依赖**：施工工具 `tools/rooms.py` 只用标准库，测试用 `unittest`，Python 3.11 及以上就能跑。装了 `ruff` 会自动顺带 lint。

## 30 秒开新项目

```bash
git clone --depth 1 https://github.com/Holosukiyaa/ai-room-starter
cp -r ai-room-starter/python my-app        # PowerShell：Copy-Item -Recurse ai-room-starter/python my-app
cd my-app && git init

python tools/rooms.py init my_app --clean  # 包名改成 my_app，删掉示例房间（想先看示例就去掉 --clean）
python tools/rooms.py hooks                # 装上 pre-commit 门禁

python tools/rooms.py new core/auth --id C1 --title "身份认证"
python tools/rooms.py new app/server --id A1 --title "HTTP 入口" --main
```

然后对 AI 说：

> 先读 `AGENTS.md` 和 `MAP.md`，按房间规范开发，改完跑 `python tools/rooms.py check`。

先看示例：

```bash
python -m myapp.app.cli 100 50 --discount 0.9   # 共 2 项，折扣 0.90，折后合计：135.00
python -m unittest discover -s myapp -t .
python tools/rooms.py check
```

## 想法

| 概念 | 落在哪 | 谁保证 |
|---|---|---|
| 房间 | `myapp/<层>/<名字>/` 下的一个包 | `rooms.py` |
| 大门 | `__init__.py`：只有相对导入 + `__all__` | `rooms.py` |
| 私有实现 | `_xxx.py`；别的房间引用会被拦 | `rooms.py`（AST 逐行核对） |
| 连接 | `room.toml` 的 `depends`，和真实 import 双向对账 | `rooms.py` |
| 分层 / 防循环 | `pyproject.toml` 的 `layers`；依赖只能往后指，不能成环 | `rooms.py` |
| 速读卡 | `ROOM.md`，≤ 600 字 | `rooms.py` |
| 全景地图 | `MAP.md`，自动生成：房间、依赖、导出接口、mermaid 依赖图 | `rooms.py` |
| 防文档过期 | 对外接口指纹写进 `rooms.lock`：只看 `__all__` 导出的签名；可执行房间用 `interface` 声明参数文件。接口变了必须改 `ROOM.md` | `rooms.py` |

Python 没有编译器帮忙守边界，所以 `rooms.py` 把常见的绕过写法都堵上了：直接 import 内部模块、`import myapp.core` 后点属性、`importlib` / `runpy` / `pkgutil`（不管怎么导入）、`__import__`、`getattr(房间, "_私有")`、`x = 房间; x._私有`、`sys.modules` / `sys.path`（含别名和 `from sys import ...`）。这些规则防的是顺手越界，不是恶意绕过。

文档只在**公开签名变化**时才拦。每改一行就要求改文档，AI 会学会随手往 `ROOM.md` 里加空格交差；现在拦得少，每次都值得认真改。

## 目录

```text
├── AGENTS.md              # AI 开工协议
├── MAP.md                 # 自动生成的全景地图
├── pyproject.toml         # 项目信息 + [tool.rooms]：包名、layers、阈值
├── rooms.lock             # 接口指纹 + 速读卡指纹（提交进 git）
├── myapp/
│   ├── core/pricing/      # 示例 C1：纯计价逻辑
│   └── app/cli/           # 示例 A1：命令行入口（python -m myapp.app.cli）
├── tools/rooms.py         # 施工工具（单文件，只用标准库）
└── .github/workflows/     # CI：python tools/rooms.py ci
```

## 命令

| 命令 | 作用 |
|---|---|
| `init <包名> [--clean]` | 改包名（目录和 import 一起改）；`--clean` 删掉示例房间 |
| `new <层>/<名字> --id X --title 中文名 [--main]` | 新建房间并刷新地图 |
| `map` | 刷新 `MAP.md` |
| `check` | 体检，只读，CI 用 |
| `lock [--force]` | 写好 `ROOM.md` 后登记指纹；接口变了但文档没改时会拒绝 |
| `gate` | pre-commit 用：检查暂存区快照（体检 + 密钥扫描 + ruff），不会替你改文件或 `git add` |
| `test [--all] [--base main] [--dry-run]` | 只测改动的房间和依赖它们的房间；`--all` 跑全部 |
| `hooks` | 安装 pre-commit 钩子 |
| `ci` | 体检 + 全量测试（+ ruff） |

全部写成 `python tools/rooms.py <命令>`。

## 加一层

比如加 `infra`（数据库、外部 API 适配）：在 `pyproject.toml` 写 `layers = ["app", "infra", "core"]`，再 `python tools/rooms.py new infra/db --id I1 --title "数据库"`。

`core` 需要外部能力时，在 `core` 里定义 `Protocol`，由 `infra` 实现，`app` 负责装配。依赖方向保持不变。

## 用 uv / pytest / 发布

- `uv run python tools/rooms.py check`、`uv run pytest` 都能直接用。pytest 会自动收集 `tests/` 里的 unittest 用例。
- 要发布成包：在 `pyproject.toml` 加 `[build-system]`（如 hatchling），包目录就是 `myapp/`。
- 想要类型检查：`pyright` 或 `mypy` 直接跑在 `myapp/` 上即可，和房间规则不冲突。

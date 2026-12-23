# AGENTS.md — AI 开工协议

这是一个 **Python 房间式项目**：每个功能模块是一间「房间」，一间房就是一个包，路径固定为 `myapp/<层>/<房间名>/`。
房间之间只能经过对方的 `__init__.py`（大门）互相使用，`python tools/rooms.py check` 会逐行核对。

## 开工三步（不要全仓 grep）

1. **读 `MAP.md`**：几 KB，列出所有房间、编号、依赖和对外接口。先在这里定位要改哪间房。
2. **进房间读两个文件**：`ROOM.md`（速读卡，≤ 600 字）+ `__init__.py`（大门，读完它就读完了全部对外接口）。需要改实现时再读 `_xxx.py` 私有模块。
3. **改完跑**：
   ```bash
   python -m unittest discover -s myapp -t .
   python tools/rooms.py check
   ```
   0 阻断才算完成。黄灯要看，但不用为了消黄灯机械拆文件。

## 一间房长什么样

```text
myapp/core/pricing/
├── __init__.py   # 大门：只放相对导入（from ._calc import total）和 __all__
├── room.toml     # 房间护照：id / title / summary / depends / division
├── ROOM.md       # 速读卡：一句话职责 / 流程 / 例子 / 边界与雷区
├── _calc.py      # 私有实现（下划线开头）
└── tests/        # 本房测试，可以直接测自己的私有模块
```

可执行房间（`--main`）的 `__init__.py` 写 `__all__: list[str] = []`，入口放在 `__main__.py`，用 `python -m myapp.app.<名字>` 运行。

## 规则（全部由 `python tools/rooms.py check` 把关）

| 规则 | 说明 |
|---|---|
| 跨房只能走大门 | 只能 `from myapp.core.pricing import total` 或 `from myapp.core import pricing`；`myapp.core.pricing._calc` 这种直接引用内部模块会被拦 |
| 只能用对方 `__all__` 里的名字 | `from myapp.core.pricing import _helper`、`pricing._helper` 都会被拦 |
| 不准动态导入 | 房间里禁止 `importlib.import_module`、`__import__`、`eval`、`exec`、`sys.modules`、`sys.path` |
| 连接对账 | 代码里用到的房间必须写进 `room.toml` 的 `depends`，反之亦然 |
| 依赖方向 | 只能沿 `layers` 往后指：`app` 可以用 `core`，`core` 不能用 `app` |
| 不准循环依赖 | A → B → A 直接阻断 |
| 大门要纯 | `__init__.py` 只放相对导入和 `__all__`，不写实现 |
| 速读卡 | `ROOM.md` ≤ 600 个非空白字符、≤ 2 KB，不能留「待填写」 |
| **接口变了，`ROOM.md` 必须跟着改** | 然后 `python tools/rooms.py lock` |
| `MAP.md` 必须是最新的 | `python tools/rooms.py map` 生成，不要手改 |

「接口变了」指导出名字、函数签名、类的公开方法和字段有变化。改函数体、改私有代码、改文档字符串都不算，不用动 `ROOM.md`。

## 常用命令

```bash
python tools/rooms.py new core/billing --id C2 --title "计费"        # 新建库房间
python tools/rooms.py new app/server --id A2 --title "HTTP 入口" --main
python tools/rooms.py map        # 刷新 MAP.md
python tools/rooms.py check      # 体检
python tools/rooms.py lock       # 写完/改完 ROOM.md 后登记
python tools/rooms.py ci         # 体检 + 全量测试（装了 ruff 会顺便 lint）
```

## 写 ROOM.md

四段，大白话，150～300 字最好：

1. **一句话职责**
2. **流程**：用 `──▶` 画来龙去脉
3. **例子**：拿本项目的真实数据走一遍
4. **边界与雷区**：出错或边界值时会怎样

不写开发流水账，不写「仅供参考 / 不保证完整」这类免责话。

## 什么时候拆一间新房

- 一间房的职责一两句话说不清了；
- 某块逻辑要被两个以上入口复用；
- 代码超过 1200 行出黄灯，并且确实能按职责切开。

一个完整的状态机就算很长，也不要硬拆成 part1/part2。在 `room.toml` 写 `waive_size = "理由"` 即可。

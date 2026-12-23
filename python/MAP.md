# myapp · 房间地图

> 由 `python tools/rooms.py map` 生成，不要手改。
> AI 先读这里定位房间，再读该房间的 `ROOM.md` 和 `__init__.py`（= 它的全部对外接口）。

## `app/` — 应用入口：CLI / HTTP / UI，负责装配和 IO

| ID | 房间 | 模块 | 依赖 | 对外接口 | 一句话职责 |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `A1` | 命令行入口 | `myapp.app.cli` | `C1` | （可执行入口：`python -m myapp.app.cli`） | 解析命令行参数，调用 C1 计价，打印结算摘要。 |

## `core/` — 核心业务：纯逻辑，不碰 IO

| ID | 房间 | 模块 | 依赖 | 对外接口 | 一句话职责 |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `C1` | 计价规则 | `myapp.core.pricing` | - | `Discount`, `PricingError`, `total` | 校验金额和折扣，算出折后总价。纯函数，不碰 IO。 |

## 依赖图

```mermaid
flowchart LR
    A1["A1 命令行入口"]
    C1["C1 计价规则"]
    A1 --> C1
```

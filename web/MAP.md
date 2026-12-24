# myapp-web · 房间地图

> 由 `node tools/rooms.mjs map` 生成，不要手改。
> AI 先读这里定位房间，再读该房间的 `ROOM.md` 和 `index.ts`（= 它的全部对外接口）。
> 要新组件先看 shared 层有没有现成的。

## `app/` — 应用外壳：入口、全局布局、Provider

| ID | 房间 | 引用路径 | 依赖 | 对外接口 | 一句话职责 |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `A1` | 应用外壳 | `@/app/root` | `P1` | `App` | 全局布局：顶部标题加内容区，目前只挂载结算页。 |

## `pages/` — 页面：把功能拼成一页（同层互不引用）

| ID | 房间 | 引用路径 | 依赖 | 对外接口 | 一句话职责 |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `P1` | 结算页 | `@/pages/checkout` | `F1`, `S1` | `CheckoutPage` | 输入金额和折扣，实时显示结算结果。 |

## `features/` — 业务功能：一个功能一间房（同层互不引用）

| ID | 房间 | 引用路径 | 依赖 | 对外接口 | 一句话职责 |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `F1` | 计价 | `@/features/pricing` | `S1` | `PriceSummaryProps`, `PriceSummary`, `PricingError`, `total` | 校验金额和折扣、算出折后总价，并提供结算摘要卡片。 |

## `shared/` — 公共层：ui 组件库、工具函数，不认识任何业务

| ID | 房间 | 引用路径 | 依赖 | 对外接口 | 一句话职责 |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `S1` | 基础组件 | `@/shared/ui` | - | `ButtonProps`, `Button`, `CardProps`, `Card`, `FieldProps`, `Field` | 按钮、卡片、输入框等通用组件；样式全部来自设计变量，不认识任何业务。 |

## 依赖图

```mermaid
flowchart LR
    A1["A1 应用外壳"]
    P1["P1 结算页"]
    F1["F1 计价"]
    S1["S1 基础组件"]
    A1 --> P1
    P1 --> F1
    P1 --> S1
    F1 --> S1
```

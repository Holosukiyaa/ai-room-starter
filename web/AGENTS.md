# AGENTS.md — AI 开工协议

这是一个 **React + TypeScript + Vite 房间式前端项目**：每个功能模块是一间「房间」，路径固定为 `src/<层>/<房间名>/`。
房间之间只能经过对方的 `index.ts`（大门）互相使用，`node tools/rooms.mjs check` 会逐行核对代码、样式和依赖。

## 开工三步（不要全仓 grep）

1. **读 `MAP.md`**：几 KB，列出全部房间、编号、依赖和对外接口。要写新 UI 组件前，先在这里看 `shared/` 层有没有现成的。
2. **进房间读两个文件**：`ROOM.md`（速读卡，≤ 600 字）+ `index.ts`（大门，读完它就读完了全部对外接口）。需要改实现时再读房间里的 `.tsx` / `.ts` / `.module.css`。
3. **改完跑**：
   ```bash
   node tools/rooms.mjs test    # 只测改动的房间 + 依赖它们的房间
   node tools/rooms.mjs check
   ```
   0 阻断才算完成。黄灯要看，但不用为了消黄灯机械拆文件。**不要在本地跑全量测试**，那是 CI 的事。

## 一间房长什么样

```text
src/features/pricing/
├── index.ts                 # 大门：只放 export { … } from "./…"
├── room.json                # 房间护照：id / title / summary / depends / division
├── ROOM.md                  # 速读卡：一句话职责 / 流程 / 例子 / 边界与雷区
├── pricing.ts               # 私有逻辑
├── PriceSummary.tsx         # 私有组件
├── PriceSummary.module.css  # 局部样式（CSS Modules，颜色全部用设计变量）
└── pricing.test.tsx         # 本房测试
```

四层从上到下：`app` → `pages` → `features` → `shared`。其中 `pages` 和 `features` 是**同层隔离**的：两个页面之间、两个业务功能之间不能互相引用，需要组合就在上一层的房间里拼。

全局样式只有两份，放在 `src/styles/`：
- `tokens.css`：全部设计变量（颜色、间距、字号、圆角、阴影）。
- `base.css`：极简重置。

## 测试：不是保命符

这个仓库里保命的是：TypeScript 类型检查、房间边界与样式检查、接口指纹加 `ROOM.md`、提交门禁。测试只做一件事：**证明大门的行为和 `ROOM.md` 写的一致**。不要为了「以防万一」加测试。

**写什么**
- 每个导出能力 / 组件：1 个正常路径；`ROOM.md`「边界与雷区」里的每一条：1 个用例。说明里没写的边界，要么补进说明，要么就不测。
- 组件测试用 `@testing-library/react`，从用户视角操作并断言屏幕上能看到的文字、状态和交互，不要测内部 state、私有函数或 CSS 类名。
- 修 bug：先找已有用例，往里加一个断言或一组数据；只有确实是新行为才新建用例。

**不写什么**
- **禁止快照测试**（`toMatchSnapshot` / `toMatchInlineSnapshot`，门禁直接阻断）。
- 测 React 自己能干的事（比如传个 `title` 渲染出 `title`）、测默认样板样式、同一个断言换十组数据、为凑覆盖率写断言。
- 真实网络请求、`setTimeout` 硬等。需要外部能力就通过 props 或参数传入假实现。

**删测试是正常工作**：合并重复的、删掉过时的。预算超了就先删再写。

**预算（阻断）**：每间房的测试非空行 ≤ 正式代码非空行 × `max_test_ratio`（默认 1.0，保底 80 行）。`*.test.*`、`*.spec.*` 和 `__tests__/` 里的文件都算测试。确实需要更多（复杂表单校验、多状态交互），在 `room.json` 写 `test_ratio` 和具体的 `test_ratio_reason`。

**怎么跑**：改完只跑 `node tools/rooms.mjs test`（加 `--dry-run` 先看计划）。`test --all` 留给 CI 和合并前。

## 规则（全部由 `node tools/rooms.mjs check` 把关）

| 规则 | 说明 |
|---|---|
| 跨房只能走大门 | 只能 `import { … } from "@/<层>/<房间>"`；直接引用内部文件（无论 `@/` 还是相对路径）都会被拦，`src/main.tsx` 也一样 |
| 只能用对方 `index.ts` 导出的名字 | 未导出名字、命名空间动态下标 `ns[k]`、未导出属性 `ns.x` 都会被拦 |
| 不准动态绕过 | 禁止非常量路径的 `import(expr)`、禁止 `require()`、禁止跨房 `import.meta.glob`、禁止 Node 内置模块、禁止引用房间外文件 |
| 连接对账 | 代码（含测试）里用到的房间必须写进 `room.json` 的 `depends`，反之亦然 |
| 分层与同层隔离 | 只能沿 `app → pages → features → shared` 往后指；`pages`、`features` 同层房间互不引用；禁止循环依赖 |
| 大门要纯 | `index.ts` 只放 `export { … } from "./…"`，不写实现、不写 `export *`、不转导别的房间 |
| 样式只能用 CSS Modules | 房间里不准放普通 `.css`；禁止 `!important`、`:global`、跨房 `@import` / `composes` |
| 视觉下限（设计变量与反丑） | CSS 和 TS/JSX 禁裸色值（`#hex`/`rgb`/`hsl`/`oklch` 等）；禁组件内渐变、`box-shadow` 只用 `var(--shadow-…)` 或 `none`、禁魔法 `z-index`（用 `var(--z-…)` 或 `auto/0/1/-1`）、禁 `100vw`、禁无 `:focus-visible` 的 `outline: none`；`var(--…)` 必须已定义；固定 `px`/`rem` 间距和大 `width: Npx`（>400px）出黄灯 |
| 交互无障碍底线 | 禁止给 `<div>`、`<span>` 等非交互标签直接绑 `onClick`（除非同时处理键盘事件），可点动作请用 `<button type="button">` |
| 依赖白名单 | `package.json` 里的每个 npm 包都必须在 `rooms.config.json` 的 `dependencies` 写一句用途，先确认现有依赖和浏览器原生 API 做不到再装新包 |
| 组件体量与去重 | 业务房里写了和 `shared/ui` 同名的组件出黄灯；单个 `.tsx`/`.jsx` 超过 300 行出黄灯；单房超过 1200 行出黄灯 |
| 速读卡 | `ROOM.md` ≤ 600 个非空白字符、≤ 2 KB，不能留「待填写」 |
| **接口变了，`ROOM.md` 必须跟着改** | 包含导出组件 Props、函数签名、被签名引用的本房类型和 `interface` 声明的文件；改完运行 `node tools/rooms.mjs lock` |
| `MAP.md` 必须是最新的 | `node tools/rooms.mjs map` 生成，不要手改，记得一起 `git add` |
| 不准提交密钥 | 真 Key（`sk-`、`ghp_`、`AKIA`、私钥……）和 `.env.local`、`*.pem`、`*.key` 等文件会被拦；公开模板命名 `.env.example` |

「接口变了」只看 `index.ts` 导出的签名、Props 类型和签名用到的本房类型。改组件 JSX 内部结构、改 CSS、改注释、加未导出的辅助函数都不算，不用动 `ROOM.md`。

## 界面下限（门禁之外的 4 条常识）

上面的静态规则兜住了色盘、间距、层级和焦点，剩下 4 件事机器查不到，写页面时自己盯住：

1. **一屏只给 1 个主按钮**，其余动作降成次级按钮或文字链接。
2. **长文本防撑破**：列表/表格/卡片标题加 `min-width: 0` + 截断或换行策略，真数据进来不许变形。
3. **补齐中间态**：涉及异步数据或筛选的视图，顺手把空态、加载态、报错态写完。
4. **一屏只回答 1～2 个业务问题**：别把不相关的指标和配置硬塞同一张卡片。

## 提交

`node tools/rooms.mjs hooks` 装好后，每次 `git commit` 会把**暂存区**导出到临时目录再跑体检和 `biome check`：`git add -p` 只暂存一部分时，检查的就是真正要提交的内容。门禁不会替你改文件或 `git add`；`MAP.md` 过期就运行 `node tools/rooms.mjs map` 并把它一起暂存。

## 常用命令

```bash
pnpm dev                                                        # 本地开发服务器
node tools/rooms.mjs new features/cart --id F2 --title "购物车"  # 新建房间
node tools/rooms.mjs new pages/orders --id P2 --title "订单页"
node tools/rooms.mjs map        # 刷新 MAP.md
node tools/rooms.mjs check      # 体检
node tools/rooms.mjs test       # 只测受影响的房间（--dry-run 先看计划，--all 跑全部）
node tools/rooms.mjs lock       # 写完/改完 ROOM.md 后登记
node tools/rooms.mjs ci         # biome + tsc + 体检 + 全量测试 + 构建
```

## 写 ROOM.md

四段，大白话，150～300 字最好：

1. **一句话职责**
2. **流程**：用 `──▶` 画来龙去脉
3. **例子**：拿本项目的真实数据或交互走一遍
4. **边界与雷区**：空数据、非法输入、出错或边界状态下界面怎么表现

不写开发流水账，不写「仅供参考 / 不保证完整」这类免责话。

## 什么时候拆一间新房

- 一间房的职责一两句话说不清了；
- 某个展示组件或逻辑要被两个以上页面 / 功能复用（展示原语下沉到 `shared/`，业务能力放到 `features/`）；
- 代码超过 1200 行出黄灯，并且确实能按职责切开。

一个高度内聚的编辑器或画布就算很长，也不要硬拆成 part1/part2。在 `room.json` 写 `waive_size` 说明理由即可。

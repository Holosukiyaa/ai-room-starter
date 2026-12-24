# AI-Room Web — 前端房间式开发骨架（React + TS + Vite）

从零开一个让 AI 好接手的前端项目：每个功能是一间「房间」，代码边界、CSS 作用域、设计变量和 npm 依赖都由门禁盯住，AI 两跳就能定位到要改的代码，不会到处复制组件、乱写颜色和装重复包。

施工工具 `tools/rooms.mjs` 只依赖一个纯 JS 解析器 `@babel/parser`，其余全是 Node 标准库。格式化与 lint 用 Biome 一个工具搞定。

## 30 秒开新项目

需要 Node 22.18+（或 24+）和 pnpm。

```bash
git clone --depth 1 https://github.com/Holosukiyaa/ai-room-starter
cp -r ai-room-starter/web my-app         # PowerShell：Copy-Item -Recurse ai-room-starter/web my-app
cd my-app && git init
pnpm install

node tools/rooms.mjs init my-app --clean # 改项目名，删掉示例业务房，保留 shared/ui（想先看示例就去掉 --clean）
node tools/rooms.mjs hooks               # 装上 pre-commit 门禁

node tools/rooms.mjs new features/cart --id F1 --title "购物车"
node tools/rooms.mjs new pages/home --id P1 --title "首页"
```

然后对 AI 说：

> 先读 `AGENTS.md` 和 `MAP.md`，按房间规范开发，改完跑 `node tools/rooms.mjs check`。

先看示例：

```bash
pnpm dev                     # 打开浏览器看示例结算页
node tools/rooms.mjs check   # 体检
node tools/rooms.mjs ci      # biome + tsc + 体检 + 全量测试 + 构建
```

## 想法

| 概念 | 在前端里落在哪 | 谁保证 |
|---|---|---|
| 房间 | `src/<层>/<名字>/` 下的目录 | `rooms.mjs` |
| 大门 | `index.ts`：只放 `export { … } from "./…"` | `rooms.mjs`（AST 逐行核对） |
| 私有实现 | 房间里的 `.tsx` / `.ts` / `.module.css`；跨房直接引用会被拦 | `rooms.mjs` |
| 连接 | `room.json` 的 `depends`，和真实 import 双向对账 | `rooms.mjs` |
| 分层 + 同层隔离 | `app → pages → features → shared`；`pages`、`features` 同层房间互不引用，组合放到上一层 | `rooms.mjs` |
| 样式与视觉下限 | 房间里只用 CSS Modules；颜色/阴影/层级走 `src/styles/tokens.css`（禁裸色、禁渐变、禁裸阴影、禁魔法 `z-index`、禁 `100vw`、禁 `!important`、`:global`、跨房样式引用、禁无 `:focus-visible` 的 `outline: none`、禁 `<div onClick>` 冒充按钮） | `rooms.mjs` |
| 依赖白名单 | 每个 npm 包都要在 `rooms.config.json` 的 `dependencies` 写一句用途 | `rooms.mjs` |
| 速读卡 | `ROOM.md`，≤ 600 字 | `rooms.mjs` |
| 全景地图 | `MAP.md`，自动生成：房间、依赖、导出接口、mermaid 依赖图 | `rooms.mjs` |
| 防文档过期 | 对外接口指纹写进 `rooms.lock`：看 `index.ts` 导出的组件 Props、函数签名和关联类型。接口变了必须改 `ROOM.md` | `rooms.mjs` |

**为什么前端要多管样式、同层隔离和依赖白名单**：AI 写前端最常出三类「编译能过但项目烂掉」的毛病——到处硬编码 `#3b82f6` 和 `!important` 把全局样式搞脏、`features` 互相乱引滚成网状依赖、顺手 `pnpm add` 装一堆重复包。把这几条变成静态阻断后，AI 只能用 `tokens.css` 的变量、老实复用 `shared/ui`、在上一层做组合。

**为什么文档只在接口变化时才拦**：改 JSX 内部布局、调样式、加私有 helper 都不用动 `ROOM.md`；只有导出组件 Props 或函数签名变化才拦，次数少，每次都值得认真改。

## 目录

```text
├── AGENTS.md                 # AI 开工协议
├── MAP.md                    # 自动生成的全景地图
├── rooms.config.json         # 分层、隔离层、阈值、npm 依赖白名单
├── rooms.lock                # 接口指纹 + 速读卡指纹（提交进 git）
├── biome.json                # 格式化 + lint
├── src/
│   ├── main.tsx              # 入口（挂载 app/root）
│   ├── styles/
│   │   ├── tokens.css        # 设计变量（颜色、间距、字号、圆角、阴影）
│   │   └── base.css          # 极简重置
│   ├── shared/ui/            # 示例 S1：按钮、卡片、输入框
│   ├── features/pricing/     # 示例 F1：计价逻辑 + 结算摘要卡片
│   ├── pages/checkout/       # 示例 P1：结算页
│   └── app/root/             # 示例 A1：应用外壳
├── tools/
│   ├── rooms.mjs             # 施工工具
│   └── rooms.test.mjs        # 施工工具回归测试（覆盖每条门禁）
└── .github/workflows/        # CI：node tools/rooms.mjs ci
```

## 命令

| 命令 | 作用 |
|---|---|
| `init <项目名> [--clean]` | 改项目名；`--clean` 删掉示例业务房，保留 `shared/ui` |
| `new <层>/<名字> --id X --title 中文名` | 新建房间（含组件、CSS Module、测试、说明）并刷新地图 |
| `map` | 刷新 `MAP.md` |
| `check` | 体检，只读，CI 用 |
| `lock [--force]` | 写好 `ROOM.md` 后登记指纹；接口变了但文档没改时会拒绝 |
| `gate` | pre-commit 用：检查暂存区快照（体检 + 密钥扫描 + biome），不会替你改文件或 `git add` |
| `test [--all] [--base main] [--dry-run]` | 只测改动的房间和依赖它们的房间；`--all` 跑全部 |
| `hooks` | 安装 pre-commit 钩子 |
| `ci` | biome + tsc + 体检 + 全量测试 + vite build |

全部写成 `node tools/rooms.mjs <命令>`（也可以写成 `pnpm rooms <命令>`）。

## 加一层

比如加 `entities`（领域模型和只读展示卡片）或 `widgets`（跨页复用的大块组合）：

在 `rooms.config.json` 改 `layers` 和 `isolated_layers`：

```json
"layers": ["app", "pages", "widgets", "features", "entities", "shared"],
"isolated_layers": ["pages", "widgets", "features", "entities"]
```

再 `node tools/rooms.mjs new entities/order --id E1 --title "订单模型"` 即可。

## 换样式方案或加路由 / 状态库

- 想加路由（如 `react-router`）或数据请求库（如 `@tanstack/react-query`）：装完包后在 `rooms.config.json` 的 `dependencies` 写一句用途即可通过白名单；Provider 统一放在 `app/root`。
- `.env` / `.env.production` 在 Vite 里放的是会打进前端包的公开配置，允许提交；本地私密配置放 `.env.local`（已被 `.gitignore` 和门禁拦截）。

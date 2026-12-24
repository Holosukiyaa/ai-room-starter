# AI-Room Starter — 房间式开发骨架

从零开一个**让 AI 好接手**的项目。每个功能模块是一间「房间」，每间房有三样东西：

- **大门**：唯一的对外接口文件。读完它就知道这间房能干什么。
- **私有实现**：别的房间碰不到。
- **速读卡** `ROOM.md`：600 字以内，写清职责、流程、例子和边界。

根目录有一份自动生成的 `MAP.md`，列出全部房间、依赖和对外接口。AI 先读地图，再进房间，两跳就能定位到要改的代码，不用全仓 grep。

## 选一个模板

| | [rust/](rust/) | [python/](python/) | [web/](web/)（React + TS + Vite） |
|---|---|---|---|
| 一间房是 | 一个 crate | 一个包 | 一个目录（`src/<层>/<名字>/`） |
| 大门 | `src/lib.rs`（只放私有 `mod` + `pub use`） | `__init__.py`（只放相对导入 + `__all__`） | `index.ts`（只放 `export { … } from "./…"`） |
| 边界谁守 | **编译器**：没声明的依赖、私有模块都用不了 | `tools/rooms.py` 用 AST 核对，堵上 importlib、`sys.modules` 等绕过写法 | `tools/rooms.mjs` 用 AST 核对，堵上深层 import、动态 `import()`、`require`、跨房 CSS |
| 连接声明 | 房间 `Cargo.toml` 的 `[dependencies]` | 房间 `room.toml` 的 `depends` | 房间 `room.json` 的 `depends`；`pages` / `features` 同层互不引用 |
| 前端专属 | — | — | CSS Modules + 视觉下限门禁（设计变量、禁裸色/渐变/裸阴影/魔法 `z-index`/`100vw`/`<div onClick>`）、npm 依赖白名单、组件 Props 指纹、禁快照 |
| 施工工具 | `cargo xtask <命令>` | `python tools/rooms.py <命令>`（只用标准库） | `node tools/rooms.mjs <命令>`（只依赖 `@babel/parser`） |
| 依赖 | Rust 工具链 | Python 3.11+ | Node 22.18+ / 24+ 与 pnpm |

三个模板的规则和命令一一对应：`init`、`new`、`map`、`check`、`lock`、`gate`、`test`、`hooks`、`ci`。

## 30 秒开新项目

```bash
git clone --depth 1 https://github.com/Holosukiyaa/ai-room-starter
cp -r ai-room-starter/rust my-app        # 或 python / web
cd my-app && git init
```

后面的步骤见各模板的 README：[rust/README.md](rust/README.md) · [python/README.md](python/README.md) · [web/README.md](web/README.md)。

开新对话时对 AI 说一句就行：

> 先读 `AGENTS.md` 和 `MAP.md`，按房间规范开发，改完跑体检。

## 三个模板都会拦什么

| 规则 | 级别 |
|---|---|
| 跨房只能走对方大门，只能用对方导出的名字 | 阻断 |
| 用到的房间必须声明；不能循环依赖 | 阻断 |
| 依赖方向只能沿分层往后指（反过来不行；前端 `pages`/`features` 同层也不互通） | 阻断 |
| 大门只做导出，不写实现 | 阻断 |
| `ROOM.md` ≤ 600 字，不能留模板占位 | 阻断 |
| **对外接口变了，`ROOM.md` 必须跟着改**（改函数体、私有代码、注释不算） | 阻断 |
| `MAP.md` 必须是最新的 | 阻断 |
| 不准提交真 Key（`sk-`、`ghp_`、`AKIA`、私钥……）和密钥 / 本地私密配置文件 | 阻断 |
| **测试预算**：每间房测试行数 ≤ 正式代码 × 1.0（保底 80 行），放宽要写理由 | 阻断 |
| 前端专属：CSS Modules + 视觉下限（禁裸色/渐变/裸阴影/魔法 `z-index`/`100vw`/无焦点 `outline: none`/`<div onClick>`）、npm 依赖白名单、禁快照测试 | 阻断 |
| 单房代码超过 1200 行（前端单组件超 300 行、与 `shared/ui` 重名、手写 `px` 间距、写死 `width > 400px`） | 黄灯 |

提交钩子检查的是**暂存区快照**：`git add -p` 只暂存一部分时，查的就是真正要提交的内容；钩子不会替你改文件或 `git add`。

## 测试不是保命符

AI 很容易把测试当成保命符：写测试显得认真，删测试显得冒险，于是测试只增不减，全量一跑就是几十分钟。三个模板用三样东西管住它：

1. **测试预算（阻断）**：测试行数超过正式代码就拦；确实需要更多，必须在房间配置里写明倍数和理由。Rust 内联的 `#[cfg(test)]` 也算，藏不了；前端额外禁止 `.toMatchSnapshot()`。
2. **只跑受影响的房间**：`test` 命令按 git 改动和依赖图算出要测哪几间房；全量留给 CI。
3. **AGENTS.md 讲清楚测什么**：只测大门的行为和 `ROOM.md` 里的边界；删重复测试是正常工作。

每条规则在三个模板里都有回归测试（Rust：`rust/xtask/src/tests.rs`，Python：`python/tools/test_rooms.py`，Web：`web/tools/rooms.test.mjs`），用例就是对应的绕过写法。

> 旧版多语言骨架（Python 脚本扫描 py/ts/js/rs）保留在 tag [`v1-multilang`](https://github.com/Holosukiyaa/ai-room-starter/tree/v1-multilang)。

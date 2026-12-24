# AI-Room RS — Rust 房间式开发骨架

从零开一个让 AI 好接手的 Rust 项目：**一间房 = 一个 crate**，边界交给编译器，AI 两跳就能定位到要改的代码。

只依赖 Rust 工具链。施工工具是仓库自带的 `cargo xtask`，用 Rust 写成。

## 30 秒开新项目

```bash
git clone --depth 1 https://github.com/Holosukiyaa/ai-room-starter
cp -r ai-room-starter/rust my-app   # PowerShell：Copy-Item -Recurse ai-room-starter/rust my-app
cd my-app && git init

cargo xtask init my-app --clean  # 改项目名，删掉示例房间（想先看示例就去掉 --clean）
cargo xtask hooks                # 装上 pre-commit 门禁

cargo xtask new core/auth --id C1 --title "身份认证"
cargo xtask new app/server --id A1 --title "HTTP 入口" --bin
```

然后对 AI 说：

> 先读 `AGENTS.md` 和 `MAP.md`，按房间规范开发，改完跑 `cargo xtask check`。

## 想法

| 概念 | 在 Rust 里落在哪 | 谁保证 |
|---|---|---|
| 房间 | `<层>/<名字>/` 下的一个 crate | Cargo |
| 大门（ports） | `src/lib.rs`，只有私有 `mod` + `pub use` | 编译器的可见性 + xtask |
| 私有实现（code） | `src/` 下的其他模块 | 编译器：外部看不到 |
| 连接（connections） | 房间 `Cargo.toml` 的 `[dependencies]` | 编译器：没声明就用不了；Cargo：禁止循环 |
| 房间护照 | `[package.metadata.room]`：id / title / summary / division | xtask |
| 速读卡 | `ROOM.md`，≤ 600 字 | xtask |
| 全景地图 | `MAP.md`，自动生成：房间、依赖、导出的接口、mermaid 依赖图 | xtask |
| 防文档过期 | 对外接口指纹写进 `rooms.lock`：从 `lib.rs` 的导出出发，只看签名；可执行房间用 `interface` 声明参数文件。接口变了必须改 `ROOM.md` | xtask |
| 分层 | 根 `Cargo.toml` 的 `layers`，依赖只能往后指 | xtask |

**为什么不用正则扫 import**：Rust 的 crate 边界本身就是最硬的门禁。没声明的房间、别人的私有模块，编译直接失败。编译器管不到的只有「按文件路径把别人的源码抄进来」：`#[path]` 和 `include!`。xtask 按 token 扫描把这两个口子堵上（注释、字符串不会误报，藏在其他宏参数里的也能找到），再管分层方向、门面纯度、文档、地图和密钥。

**为什么文档只在接口变化时才拦**：每改一行就要求改文档，AI 会学会随手往 `ROOM.md` 里加空格交差。现在只有公开签名、公开类型或导出变了才拦，次数少，每次都值得认真改。

## 目录

```text
├── AGENTS.md            # AI 开工协议（Codex / Claude Code / Cursor 等都会读）
├── MAP.md               # 自动生成的全景地图
├── Cargo.toml           # 工作区：成员、layers、阈值、lints、房间登记
├── rooms.lock           # 接口指纹 + 速读卡指纹（提交进 git）
├── core/pricing/        # 示例 C1：纯计价逻辑（库房间）
├── app/cli/             # 示例 A1：命令行入口（--bin 房间，依赖 C1）
├── xtask/               # 施工工具：cargo xtask <命令>
└── .github/workflows/   # CI：cargo xtask ci
```

## 命令

| 命令 | 作用 |
|---|---|
| `cargo xtask init <名字> [--clean]` | 改项目名；`--clean` 删掉示例房间 |
| `cargo xtask new <层>/<名字> --id X --title 中文名 [--bin]` | 新建房间，自动登记到工作区、刷新地图 |
| `cargo xtask map` | 刷新 `MAP.md` |
| `cargo xtask check` | 体检，只读，CI 用 |
| `cargo xtask lock [--force]` | 写好 `ROOM.md` 后登记指纹；接口变了但文档没改时会拒绝 |
| `cargo xtask gate` | pre-commit 用：检查暂存区快照（体检 + 密钥扫描 + fmt），不会替你改文件或 `git add` |
| `cargo xtask test [--all] [--base main] [--dry-run]` | 只测改动的房间和依赖它们的房间；`--all` 跑全部 |
| `cargo xtask hooks` | 安装 pre-commit 钩子 |
| `cargo xtask ci` | fmt + 体检 + clippy + 全量测试 |

## 加一层

比如想加 `infra`（数据库、外部 API 适配）：

```toml
# 根 Cargo.toml
members = ["core/*", "infra/*", "app/*", "xtask"]

[workspace.metadata.rooms]
layers = ["app", "infra", "core"]   # app → infra → core
layer_labels = { app = "...", infra = "外部适配：数据库 / HTTP 客户端", core = "..." }
```

`core` 需要外部能力时，在 `core` 里定义 trait，由 `infra` 实现，`app` 负责装配。依赖方向保持不变。

## 规模

- 每间房的 `src/` 建议 300～1200 行。房间多了也只是 `MAP.md` 多几行。
- 编译慢了：房间是独立 crate，本身就有增量编译和并行编译的好处。改一间房只重编它和依赖它的房间。
- 需要观测时，给入口房间加 `tracing`，在门面函数上用 `#[tracing::instrument]`。

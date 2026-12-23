# AGENTS.md — AI 开工协议

这是一个 **Rust 房间式工作区**：每个功能模块是一间「房间」，**一间房 = 一个 crate**，路径固定为 `<层>/<房间名>/`。
房间之间的边界由 Rust 编译器守，不靠自觉。

## 开工三步（不要全仓 grep）

1. **读 `MAP.md`**：几 KB，列出所有房间、编号、依赖和对外接口。先在这里定位要改哪间房。
2. **进房间读两个文件**：`ROOM.md`（速读卡，≤ 600 字）+ `src/lib.rs`（门面，读完它就读完了全部对外接口）。需要改实现时再读 `src/` 里的私有模块。
3. **改完跑**：
   ```bash
   cargo test -p <crate名>
   cargo xtask check
   ```
   0 阻断才算完成。黄灯要看，但不用为了消黄灯机械拆文件。

## 一间房长什么样

```text
core/pricing/
├── Cargo.toml   # 房间护照：[package.metadata.room] 写 id / title / summary / division
│                # [dependencies] 写它用到的其他房间 —— 这就是「连接」，编译器校验
├── ROOM.md      # 速读卡：一句话职责 / 流程 / 例子 / 边界与雷区
├── src/
│   ├── lib.rs   # 门面：只放私有 mod 和 pub use
│   └── *.rs     # 私有实现
└── tests/       # 集成测试：只能碰公开接口
```

可执行入口（`--bin` 房间）没有 `lib.rs`，用 `src/main.rs`，只做装配和 IO。

## 规则

| 规则 | 谁来守 |
|---|---|
| 用别的房间，必须在本房 `Cargo.toml` 的 `[dependencies]` 写 `<crate名>.workspace = true` | 编译器（没写就编译不过） |
| 只能用对方 `lib.rs` 导出的东西 | 编译器（私有模块外部看不到） |
| 房间之间不能循环依赖 | Cargo |
| 依赖方向只能沿 `layers` 往后指：`app` 可以用 `core`，`core` 不能用 `app` | `cargo xtask check` |
| `lib.rs` 只放私有 `mod` 和 `pub use`，不准 `pub mod`、不准写实现 | `cargo xtask check` |
| 不准用 `#[path]` 跨目录引用源码 | `cargo xtask check` |
| `ROOM.md` ≤ 600 个非空白字符、≤ 2 KB，不能留「待填写」 | `cargo xtask check` |
| **对外接口变了，`ROOM.md` 必须跟着改**，然后 `cargo xtask lock` | `cargo xtask check` |
| `MAP.md` 必须是最新的（`cargo xtask map` 生成，不要手改） | `cargo xtask check` |
| 对外接口要写 `///` 文档注释 | `missing_docs` lint |

「对外接口变了」指公开函数签名、公开类型、公开字段、公开方法、`pub use` 有变化。改函数体、改私有代码、改注释都不算，不用动 `ROOM.md`。

## 常用命令

```bash
cargo xtask new core/billing --id C2 --title "计费"      # 新建库房间
cargo xtask new app/server --id A2 --title "HTTP 入口" --bin
cargo xtask map                 # 刷新 MAP.md
cargo xtask check               # 体检
cargo xtask lock                # 写完/改完 ROOM.md 后登记
cargo xtask ci                  # fmt + 体检 + clippy + 全量测试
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
- `src/` 超过 1200 行出黄灯，并且确实能按职责切开。

一个完整的状态机就算很长，也不要硬拆成 part1/part2。在 `[package.metadata.room]` 写 `waive_size = "理由"` 即可。

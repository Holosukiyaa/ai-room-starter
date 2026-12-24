# AGENTS.md — AI 开工协议

这是一个 **Rust 房间式工作区**：每个功能模块是一间「房间」，**一间房 = 一个 crate**，路径固定为 `<层>/<房间名>/`。
房间之间的边界由 Rust 编译器守，不靠自觉。

## 开工三步（不要全仓 grep）

1. **读 `MAP.md`**：几 KB，列出所有房间、编号、依赖和对外接口。先在这里定位要改哪间房。
2. **进房间读两个文件**：`ROOM.md`（速读卡，≤ 600 字）+ `src/lib.rs`（门面，读完它就读完了全部对外接口）。需要改实现时再读 `src/` 里的私有模块。
3. **改完跑**：
   ```bash
   cargo xtask test    # 只测改动的房间 + 依赖它们的房间
   cargo xtask check
   ```
   0 阻断才算完成。黄灯要看，但不用为了消黄灯机械拆文件。**不要在本地跑 `cargo test --workspace`**，全量测试是 CI 的事。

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

可执行入口（`--bin` 房间）没有 `lib.rs`，用 `src/main.rs`，只做装配和 IO。它的「对外接口」是命令行参数：在 `[package.metadata.room]` 写 `interface = ["src/args.rs"]`，参数一变就会要求更新 `ROOM.md`。

## 测试：不是保命符

这个仓库里保命的是：编译器和房间边界、接口指纹加 `ROOM.md`、提交门禁。测试只做一件事：**证明大门的行为和 `ROOM.md` 写的一致**。不要为了「以防万一」加测试。

**写什么**
- 每个导出能力：1 个正常路径；`ROOM.md`「边界与雷区」里的每一条：1 个用例。说明里没写的边界，要么补进说明，要么就不测。
- 优先写在 `tests/api.rs`，只碰公开接口。私有函数通过公开接口间接覆盖。
- 修 bug：先找已有用例，往里加一个断言或一组数据；只有确实是新行为才新建用例。

**不写什么**
- 测私有实现细节；给构造函数、getter、常量写测试；同一个断言换十组数据；为凑覆盖率写断言。
- `sleep`、真实网络、真实数据库、巨型快照。需要外部能力就用 trait 注入假实现。
- 一间房拆出一堆 `tests/*.rs`：每个文件都会单独编译链接一次，放进同一个 `tests/api.rs` 用 `mod` 分组。

**删测试是正常工作**：合并重复的、删掉过时的。预算超了就先删再写。

**预算（阻断）**：每间房的测试非空行 ≤ 正式代码非空行 × `max_test_ratio`（默认 1.0，保底 80 行）。`tests/`、`benches/`、内联的 `#[cfg(test)]` / `#[test]`、`#[cfg(test)] mod x;` 指向的文件都算测试。确实需要更多（解析器、规则组合特别多），在 `[package.metadata.room]` 写 `test_ratio = 2.0` 和具体的 `test_ratio_reason`。

**怎么跑**：改完只跑 `cargo xtask test`（加 `--dry-run` 先看会跑哪些）。`cargo xtask test --all` 和 `cargo test --workspace` 留给 CI 和合并前。

## 规则

| 规则 | 谁来守 |
|---|---|
| 用别的房间，必须在本房 `Cargo.toml` 的 `[dependencies]` 写 `<crate名>.workspace = true` | 编译器（没写就编译不过） |
| 只能用对方 `lib.rs` 导出的东西 | 编译器（私有模块外部看不到） |
| 房间之间不能循环依赖 | Cargo |
| 依赖方向只能沿 `layers` 往后指：`app` 可以用 `core`，`core` 不能用 `app`（`[dev-dependencies]`、`[build-dependencies]` 一样算） | `cargo xtask check` |
| `lib.rs` 只放私有 `mod` 和 `pub use`，不准 `pub mod`、不准写实现 | `cargo xtask check` |
| 不准用 `#[path]`；`include!` / `include_str!` / `include_bytes!` 不能指出本房间（`src/`、`tests/` 都扫） | `cargo xtask check` |
| `ROOM.md` ≤ 600 个非空白字符、≤ 2 KB，不能留「待填写」 | `cargo xtask check` |
| **对外接口变了，`ROOM.md` 必须跟着改**，然后 `cargo xtask lock` | `cargo xtask check` |
| `MAP.md` 必须是最新的（`cargo xtask map` 生成，不要手改，记得一起 `git add`） | `cargo xtask check` |
| 不准提交真 Key（`sk-`、`ghp_`、`AKIA`、私钥……）和 `.env`、`*.pem` 等密钥文件 | `cargo xtask check` |
| 对外接口要写 `///` 文档注释 | `missing_docs` lint |

「对外接口变了」指 `lib.rs` 导出的东西（以及它们签名里用到的公开类型、公开字段、公开方法、相关 trait impl）有变化，或者 `interface` 里声明的文件变了。改函数体、改私有代码、改注释、加没导出的 `pub fn` 都不算。

## 提交

`cargo xtask hooks` 装好后，每次 `git commit` 会把**暂存区**导出到临时目录再体检：`git add -p` 只暂存一部分时，检查的就是真正要提交的内容。门禁不会替你改文件或 `git add`；`MAP.md` 过期就运行 `cargo xtask map` 并把它一起暂存。

## 孤儿规则（房间多了会碰到）

一间房是一个 crate，所以不能在第三间房里给「A 房的类型」实现「B 房的 trait」，也不能给别的房间的类型实现 `Display` 这类标准 trait。解法：

- **trait 归谁，impl 就写在谁那里**：通常是 `core` 定义 trait，`infra` 里的类型去实现它；
- **包一层 newtype**：`pub struct Shown(pub pricing::Discount);` 然后 `impl Display for Shown`。

## 常用命令

```bash
cargo xtask new core/billing --id C2 --title "计费"      # 新建库房间
cargo xtask new app/server --id A2 --title "HTTP 入口" --bin
cargo xtask map                 # 刷新 MAP.md
cargo xtask check               # 体检
cargo xtask test                # 只测受影响的房间（--dry-run 先看计划，--all 跑全部）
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

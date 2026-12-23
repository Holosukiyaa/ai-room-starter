# AI-Room Starter — 薄契约浅树房间式开发骨架

基于 `CF-Relay-Opt` 的房间式可观测思想与数学最优解抽离出的**零依赖、跨语言（Python / TypeScript / JavaScript / Rust）启动骨架**。

相比原版重型框架，本骨架做了三项针对性优化：
- **压薄胶水税**：用薄导出门面 + 静态边界扫描取代厚重透传层（目标 `ports/` 占比 ≤ 15%）；
- **按字数卡文档**：`docs/room.md` 硬卡 ≤ 600 字 / 2 KB，彻底防止长段落绕过；
- **极速本地门禁**：用几 KB 的自动生成 `MAP.md` 替代 MB 级前端数据打包，本地提交门禁秒级完成。

---

## 30 秒开启一个新项目

### 1. 克隆或复制本骨架作为你的新项目
```powershell
git clone https://github.com/Holosukiyaa/ai-room-starter.git my-new-project
Set-Location my-new-project
Remove-Item -Recurse -Force .git
git init
```

### 2. 安装 Git 守门钩子
```powershell
python -B tools/sync_loop.py install-hooks
```

### 3. 改配置 & 建你的第一间真实房间
1. 打开 `arch.policy.json`，按需修改 `project_name`、`roots`（建议 2～4 个顶层域，如 `core` / `app` / `infra`）和 `sync_loop.fast_test_command`。
2. 删掉示例房 `core/example_calc`、`app/example_cli`（或直接参考它们改名），用脚手架一键建新房：
   ```powershell
   python -B tools/new_room.py --root core --name auth --id C1 --title "身份认证" --lang py
   python -B tools/new_room.py --root app  --name api  --id A1 --title "接口入口" --lang py
   ```
   > 支持 `--lang py` / `ts` / `js` / `rs`（Rust 项目只需在 `src/lib.rs` 里用 `#[path = "../<root>/<name>/ports/entry.rs"] pub mod <name>;` 挂载）。

### 4. 让 AI 读 `AGENTS.md` 和 `MAP.md` 直接开干
开始新对话时只需告诉 AI：
> “先读 `AGENTS.md` 和 `MAP.md`，按仓库的房间规范开发，改完跑 `python -B tools/check.py --write-map`。”

---

## 目录一览

```text
ai-room-starter/
├── AGENTS.md           # 给 AI 看的开机协议与 7 项标准
├── MAP.md              # 自动生成的全景地图（AI 第一跳入口）
├── arch.policy.json    # 7 项数值阈值、域定义、例外登记与快测命令
├── .githooks/          # pre-commit（体检+隔离+快测）与 commit-msg（零口子文档同步）
├── core/               # 示例顶层域 1：核心业务逻辑
│   └── example_calc/   # 示例房 C1（ports/ + code/ + docs/）
├── app/                # 示例顶层域 2：应用入口编排
│   └── example_cli/    # 示例房 A1（通过 ports/ 调 C1 的 ports/）
├── tests/              # 极速冒烟单元测试
└── tools/
    ├── check.py        # 7 项指标体检 + MAP.md 生成器（仅用 Python 标准库）
    ├── new_room.py     # 一键创建新房间脚手架
    ├── sync_loop.py    # Git Hooks 与提交门禁核心引擎
    └── doc_baseline.json
```

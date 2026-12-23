# AGENTS.md — AI 协作与房间架构操作手册

本仓库采用 **「薄契约浅树房间式架构（AI-Room Starter）」**，专为 AI 快速定位、低返工改代码设计。所有 AI 代理与人类开发者必须遵守以下流程与数值标准。

---

## 一、AI 开工 3 步标准动作（禁止盲目全仓 grep）

1. **一跳看全景**：先读根目录 `MAP.md`（仅几 KB），立刻定位目标房间路径与依赖关系。
2. **两跳进房间**：只读取目标房间的 `ports/room.json` + `docs/room.md`（≤ 600 字），确认职责、输入输出与雷区后再读 `code/`。
3. **改完立刻体检**：任何改动完成后，必须运行：
   ```bash
   python -B tools/check.py --write-map
   ```
   确保 **硬红线 0 阻断**，并关注黄灯预警。

---

## 二、铁律：三格房间结构（`ports/` · `code/` · `docs/`）

每个功能模块是一间「房间」，目录深度控制在 **1～2 层**（`<顶层域>/<房间名>/`）：

- `ports/room.json`：机器可读的房间语义护照（`id`、`name`、`summary`、`inputs`、`outputs`、`connections`、`division`）。
- `ports/entry.<ext>`：**薄导出大门**（Python/JS/TS/Rust）。优先使用语言原生导出/重导出，**不要手写臃肿的一对一透传样板**（把 `ports/` 全仓占比压在 **≤ 15%**，超过 20% 会触发黄灯）。
- `code/impl.<ext>`：纯内部实现。**严禁跨房直接导入/引用**（如 `use crate::...` 或导入其他房间路径）；所需外部能力一律由 `ports/` 显式传入或通过接口注入。
- `docs/room.md`：速读卡。写清「一句话职责 + 简单流程/边界雷区」，**按字数硬卡 ≤ 600 有效字符（且 ≤ 2 KB）**，禁止把几千字塞进超长段落。

---

## 三、7 项自动化标准（3 硬红线 + 4 黄灯区间）

### 硬红线（阻断提交，0 容忍）
1. **越界私联数 = `0`**：`code/` 内严禁直接引用其他房间；`ports/` 跨房引用必须走对方 `ports/`。
2. **连接漏报 / 文档漂移 = `0`**：`ports/` 真实跨房引用必须全部登记在 `ports/room.json`；改动某房 `code/` 或 `ports/` 时，必须同步修改 `docs/room.md`，或在 commit message 写明：
   `<房间ID>: 说明未改理由：<至少6字具体原因>`（禁止 `wip`/`tmp` 敷衍）。
3. **速读卡体积 ≤ `600` 有效字符 / `2 KB`**：保持 3 秒认知恢复。

### 黄灯区间（预警提醒，不死卡，禁止机械劈文件）
4. **单房间代码量**：甜区 **300～700 行**；`< 100` 行（非骨架房）或 `> 1,000` 行亮黄灯。遇到确实高内聚的模块可在 `arch.policy.json` 的 `waivers.rooms` 登记例外，**严禁为了凑行数把完整状态机机械劈成 `part1`/`part2`**。
5. **目录有效深度**：**≤ 2 层**（`≥ 3` 层亮黄灯）。
6. **门面/胶水占比**：全仓 `ports/` 代码占比 **≤ 15%**（`> 20%` 亮黄灯）。
7. **本地快门禁耗时**：**≤ 3 秒**（重测试与可视化构建放到 CI，严禁把 MB 级自动生成产物提交进 Git）。

---

## 四、常用命令

```bash
# 1. 新建一间房（支持 --lang py | ts | js | rs）
python -B tools/new_room.py --root core --name billing --id C2 --title "计费引擎" --lang py

# 2. 运行 7 项架构体检并刷新 MAP.md
python -B tools/check.py --write-map

# 3. 刷新文档防过期哈希基线
python -B tools/check.py --record-baseline --write-map

# 4. 启用本地 Git Hooks（pre-commit + commit-msg 零口子门禁）
python -B tools/sync_loop.py install-hooks

# 5. 查看当前改动涉及的房间与同步状态
python -B tools/sync_loop.py status
```

//! 生成 MAP.md：AI 的第一跳。内容只随房间、依赖、导出变化，不随行数抖动。

use crate::check::Facts;
use crate::ws::Workspace;
use std::fmt::Write;

pub fn render(ws: &Workspace, facts: &[Facts]) -> String {
    let cfg = &ws.config;
    let mut s = String::new();
    let _ = writeln!(s, "# {} · 房间地图\n", cfg.project);
    s.push_str("> 由 `cargo xtask map` 生成，不要手改。\n");
    s.push_str(
        "> AI 先读这里定位房间，再读该房间的 `ROOM.md` 和 `src/lib.rs`（= 它的全部对外接口）。\n\n",
    );

    for layer in &cfg.layers {
        let label = cfg.labels.get(layer).map(String::as_str).unwrap_or("");
        let _ = writeln!(s, "## `{layer}/` — {label}\n");
        let rows: Vec<_> = ws
            .rooms
            .iter()
            .zip(facts)
            .filter(|(r, _)| r.layer == *layer)
            .collect();
        if rows.is_empty() {
            let _ = writeln!(
                s,
                "_暂无房间：`cargo xtask new {layer}/<名字> --id <编号> --title <中文名>`_\n"
            );
            continue;
        }
        s.push_str("| ID | 房间 | crate · 路径 | 依赖 | 对外接口 | 一句话职责 |\n");
        s.push_str("| :-- | :-- | :-- | :-- | :-- | :-- |\n");
        for (r, f) in rows {
            let deps: Vec<String> = r
                .dep_crates
                .iter()
                .filter_map(|d| ws.room_by_crate(d))
                .map(|d| format!("`{}`", d.id()))
                .collect();
            let exports = if r.lib_src.is_none() && r.has_bin {
                "（可执行入口）".to_string()
            } else {
                let names: Vec<String> = f.exports.iter().map(|e| format!("`{e}`")).collect();
                or_dash(names.join(", "))
            };
            let _ = writeln!(
                s,
                "| `{}` | {} | `{}` · `{}` | {} | {} | {} |",
                r.id(),
                r.title(),
                r.crate_name,
                r.rel,
                or_dash(deps.join(", ")),
                exports,
                r.field("summary").replace('|', "\\|").replace('\n', " ")
            );
        }
        s.push('\n');
    }

    if !ws.rooms.is_empty() {
        s.push_str("## 依赖图\n\n```mermaid\nflowchart LR\n");
        for r in &ws.rooms {
            let _ = writeln!(s, "    {}[\"{} {}\"]", node(r.id()), r.id(), r.title());
        }
        for r in &ws.rooms {
            for d in r.dep_crates.iter().filter_map(|d| ws.room_by_crate(d)) {
                let _ = writeln!(s, "    {} --> {}", node(r.id()), node(d.id()));
            }
        }
        s.push_str("```\n");
    }
    s
}

fn or_dash(s: String) -> String {
    if s.is_empty() { "-".into() } else { s }
}

fn node(id: &str) -> String {
    if id.is_empty() {
        "unnamed".into()
    } else {
        id.into()
    }
}

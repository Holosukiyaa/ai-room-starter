//! 按改动算出要测哪些房间：改了的房间 + 依赖它们的房间（沿依赖图反向找）。

use crate::ws::Workspace;
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::path::Path;
use std::process::Command;

#[derive(Debug, PartialEq)]
pub enum Plan {
    /// 跑全部，附原因。
    All(String),
    /// 要测的 crate（房间 + 可能的 xtask）。
    Crates(Vec<String>),
    /// 改动不涉及任何代码。
    Nothing,
}

/// 相对项目根目录的改动文件：工作区 + 暂存区相对 HEAD，加上未跟踪文件；
/// `base` 给了就再加上 `base...HEAD` 的提交差异。拿不到（不是 git 仓库、还没有提交）时返回 None。
pub fn changed_files(root: &Path, base: Option<&str>) -> Option<Vec<String>> {
    let git = |args: &[&str]| -> Option<Vec<String>> {
        let out = Command::new("git")
            .args(["-c", "core.quotepath=false"])
            .args(args)
            .current_dir(root)
            .output()
            .ok()?;
        if !out.status.success() {
            return None;
        }
        Some(
            String::from_utf8_lossy(&out.stdout)
                .lines()
                .filter(|l| !l.trim().is_empty())
                .map(|l| l.trim().replace('\\', "/"))
                .collect(),
        )
    };
    let mut files = git(&["diff", "--name-only", "--relative", "HEAD"])?;
    files.extend(git(&["ls-files", "--others", "--exclude-standard"])?);
    if let Some(b) = base {
        files.extend(git(&[
            "diff",
            "--name-only",
            "--relative",
            &format!("{b}...HEAD"),
        ])?);
    }
    files.sort();
    files.dedup();
    Some(files)
}

pub fn plan(ws: &Workspace, changed: &[String]) -> Plan {
    let mut hit: BTreeSet<String> = BTreeSet::new();
    let mut xtask = false;
    for path in changed {
        if path == "Cargo.toml" || path == "Cargo.lock" || path.starts_with(".cargo/") {
            return Plan::All(format!("根配置 {path} 变了"));
        }
        if path.starts_with("xtask/") {
            xtask = true;
            continue;
        }
        if let Some(r) = ws
            .rooms
            .iter()
            .find(|r| path.starts_with(&format!("{}/", r.rel)))
        {
            hit.insert(r.crate_name.clone());
        }
    }
    // 反向依赖：谁依赖了改动的房间，谁也要测（dev 依赖同样算）
    let mut dependents: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
    for r in &ws.rooms {
        for d in r.dep_crates.iter().chain(&r.dev_dep_crates) {
            dependents
                .entry(d.as_str())
                .or_default()
                .push(&r.crate_name);
        }
    }
    let mut all = hit.clone();
    let mut queue: VecDeque<String> = hit.into_iter().collect();
    while let Some(c) = queue.pop_front() {
        for d in dependents.get(c.as_str()).into_iter().flatten() {
            if all.insert(d.to_string()) {
                queue.push_back(d.to_string());
            }
        }
    }
    let mut crates: Vec<String> = all.into_iter().collect();
    if xtask {
        crates.push("xtask".into());
    }
    if crates.is_empty() {
        Plan::Nothing
    } else {
        Plan::Crates(crates)
    }
}

//! 房间式施工工具。用法：cargo xtask <命令>（不带参数看帮助）。

mod affected;
mod api;
mod check;
mod map;
mod scaffold;
mod secrets;
mod ws;

#[cfg(test)]
mod tests;

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let rest = args.get(1..).unwrap_or(&[]);
    let root = ws::root();
    let result = match args.first().map(String::as_str) {
        Some("init") => scaffold::init(&root, rest),
        Some("new") => scaffold::new_room(&root, rest),
        Some("map") => cmd_map(&root),
        Some("check") => cmd_check(&root),
        Some("lock") => cmd_lock(&root, rest.iter().any(|a| a == "--force")),
        Some("gate") => gate(&root, true),
        Some("test") => cmd_test(&root, rest),
        Some("hooks") => cmd_hooks(&root),
        Some("ci") => cmd_ci(&root),
        _ => {
            println!("{}", HELP.trim());
            Ok(())
        }
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("{e}");
            ExitCode::FAILURE
        }
    }
}

const HELP: &str = r#"
房间式施工工具 · cargo xtask <命令>

  init <项目名> [--clean]                        从模板开新项目（--clean 删掉示例房间）
  new <层>/<名字> --id X --title 中文名 [--bin]   新建一间房（默认库房间，--bin 为可执行入口）
  map                                            刷新 MAP.md
  check                                          体检（只读，CI 用）
  lock [--force]                                 登记接口指纹（改完 ROOM.md 后运行）
  gate                                           提交前门禁：检查暂存区快照 + fmt
  test [--all] [--base <分支>] [--dry-run]       只测改动的房间和依赖它们的房间（--all 跑全部）
  hooks                                          安装 git pre-commit 钩子
  ci                                             fmt + 体检 + clippy + 全量测试
"#;

pub(crate) fn cmd_map(root: &Path) -> Result<(), String> {
    let w = ws::load_at(root)?;
    let facts = check::analyze_all(&w);
    let text = map::render(&w, &facts);
    let path = w.root.join(check::MAP_FILE);
    let old = fs::read_to_string(&path)
        .unwrap_or_default()
        .replace("\r\n", "\n");
    if old != text {
        fs::write(&path, &text).map_err(|e| e.to_string())?;
        println!("已刷新 {}（{} 间房）", check::MAP_FILE, w.rooms.len());
    } else {
        println!("{} 已是最新", check::MAP_FILE);
    }
    Ok(())
}

fn cmd_check(root: &Path) -> Result<(), String> {
    let t0 = Instant::now();
    let w = ws::load_at(root)?;
    let facts = check::analyze_all(&w);
    let report = check::check(&w, &facts, true);
    print_report(&w, &facts, &report, t0)
}

fn print_report(
    w: &ws::Workspace,
    facts: &[check::Facts],
    report: &check::Report,
    t0: Instant,
) -> Result<(), String> {
    println!("=== 房间体检 · {} 间房 ===", w.rooms.len());
    for (r, f) in w.rooms.iter().zip(facts) {
        let (budget, _) = check::test_budget(w, r, f);
        println!(
            "  {:<4} {:<10} {:<20} 代码 {:>5} 行 · 测试 {:>4}/{} 行",
            r.id(),
            r.title(),
            r.rel,
            f.lines,
            f.test_lines,
            budget
        );
    }
    for e in &report.errors {
        println!("[阻断] {e}");
    }
    for wn in &report.warnings {
        println!("[黄灯] {wn}");
    }
    let secs = t0.elapsed().as_secs_f32();
    if report.errors.is_empty() {
        println!("结论：通过（{} 条黄灯，{secs:.2}s）", report.warnings.len());
        Ok(())
    } else {
        Err(format!("结论：未通过，{} 处阻断", report.errors.len()))
    }
}

fn cmd_lock(root: &Path, force: bool) -> Result<(), String> {
    let w = ws::load_at(root)?;
    let facts = check::analyze_all(&w);
    let old = check::read_lock(&w.root);
    let mut refused = Vec::new();
    let mut entries = std::collections::BTreeMap::new();
    for (r, f) in w.rooms.iter().zip(&facts) {
        if r.id().is_empty() {
            refused.push(format!("{} 缺少 metadata.room.id", r.rel));
            continue;
        }
        match &f.doc {
            None => refused.push(format!("{} 缺少 ROOM.md", r.tag())),
            Some(d) if d.contains(check::PLACEHOLDER) => {
                refused.push(format!("{} 的 ROOM.md 还是模板", r.tag()))
            }
            _ => {}
        }
        if let Some((api0, doc0)) = old.get(r.id())
            && *api0 != f.api
            && *doc0 == f.doc_hash()
            && !force
        {
            refused.push(format!(
                "{} 对外接口变了但 ROOM.md 没改。先更新速读卡；确实不影响说明时用 cargo xtask lock --force",
                r.tag()
            ));
        }
        entries.insert(r.id().to_string(), (f.api.clone(), f.doc_hash()));
    }
    if !refused.is_empty() {
        return Err(format!("没有登记：\n  - {}", refused.join("\n  - ")));
    }
    check::write_lock(&w.root, &entries)?;
    println!("已登记 {} 间房到 {}", entries.len(), check::LOCK_FILE);
    Ok(())
}

/// 暂存区快照：把 git 索引里的内容导出到临时目录，检查的就是「真正要提交的东西」。
/// `git add -p` 部分暂存时，未暂存的改动不会影响结果。
pub(crate) struct Snapshot {
    dir: PathBuf,
    /// 项目在快照里的位置（项目可能是仓库的子目录）。
    pub(crate) project: PathBuf,
}

impl Snapshot {
    pub(crate) fn staged(root: &Path) -> Result<Self, String> {
        let git = |args: &[&str]| -> Result<String, String> {
            let out = Command::new("git")
                .args(args)
                .current_dir(root)
                .output()
                .map_err(|e| format!("无法运行 git：{e}"))?;
            if !out.status.success() {
                return Err(format!(
                    "git {} 失败（当前目录是 git 仓库吗？）：{}",
                    args.join(" "),
                    String::from_utf8_lossy(&out.stderr).trim()
                ));
            }
            Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
        };
        let top = PathBuf::from(git(&["rev-parse", "--show-toplevel"])?);
        let prefix = git(&["rev-parse", "--show-prefix"])?;
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!("ai-room-gate-{}-{nanos}", std::process::id()));
        fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
        let snap = Snapshot {
            project: dir.join(&prefix),
            dir,
        };
        let dest = format!("{}/", snap.dir.to_string_lossy().replace('\\', "/"));
        let out = Command::new("git")
            .args([
                "checkout-index",
                "--all",
                "--force",
                &format!("--prefix={dest}"),
            ])
            .current_dir(&top)
            .output()
            .map_err(|e| e.to_string())?;
        if !out.status.success() {
            return Err(format!(
                "导出暂存区失败：{}",
                String::from_utf8_lossy(&out.stderr).trim()
            ));
        }
        Ok(snap)
    }
}

impl Drop for Snapshot {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}

/// 提交前门禁：只看暂存区。MAP.md 过期时直接拦下，不替你偷偷 git add。
pub(crate) fn gate(root: &Path, fmt: bool) -> Result<(), String> {
    let t0 = Instant::now();
    let snap = Snapshot::staged(root)?;
    println!("[gate] 检查暂存区快照（未暂存的改动不参与）");
    let w = ws::load_at(&snap.project)?;
    let facts = check::analyze_all(&w);
    let report = check::check(&w, &facts, false);
    print_report(&w, &facts, &report, t0)?;
    if fmt && has_subcommand("fmt") {
        cargo_in(&snap.project, &["fmt", "--all", "--", "--check"])
            .map_err(|_| "暂存的代码格式不对：运行 cargo fmt 后重新 git add".to_string())?;
    }
    println!("[gate] 通过（{:.2}s）", t0.elapsed().as_secs_f32());
    Ok(())
}

/// 只测受影响的房间：本地和 AI 默认用这个；全量测试交给 `--all` 和 CI。
fn cmd_test(root: &Path, args: &[String]) -> Result<(), String> {
    let has = |flag: &str| args.iter().any(|a| a == flag);
    let base = args
        .iter()
        .position(|a| a == "--base")
        .and_then(|i| args.get(i + 1))
        .map(String::as_str);
    let w = ws::load_at(root)?;
    let plan = if has("--all") {
        affected::Plan::All("指定了 --all".into())
    } else {
        match affected::changed_files(root, base) {
            Some(files) => affected::plan(&w, &files),
            None => affected::Plan::All("拿不到 git 改动（不是 git 仓库或还没有提交）".into()),
        }
    };
    let mut cmd = vec!["test".to_string()];
    match &plan {
        affected::Plan::Nothing => {
            println!("[test] 改动没有涉及任何房间或 xtask，不用跑测试");
            return Ok(());
        }
        affected::Plan::All(why) => {
            println!("[test] 跑全部：{why}");
            cmd.push("--workspace".into());
        }
        affected::Plan::Crates(crates) => {
            let ids: Vec<String> = crates
                .iter()
                .map(|c| {
                    w.room_by_crate(c)
                        .map(|r| r.id().to_string())
                        .unwrap_or_else(|| c.clone())
                })
                .collect();
            println!("[test] 将测试：{}", ids.join(" "));
            for c in crates {
                cmd.push("-p".into());
                cmd.push(c.clone());
            }
        }
    }
    println!("[test] cargo {}", cmd.join(" "));
    if has("--dry-run") {
        return Ok(());
    }
    let refs: Vec<&str> = cmd.iter().map(String::as_str).collect();
    cargo_in(root, &refs)
}

fn cmd_hooks(root: &Path) -> Result<(), String> {
    let dir = root.join(".githooks");
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let hook = dir.join("pre-commit");
    fs::write(
        &hook,
        "#!/bin/sh\n# 由 cargo xtask hooks 安装：提交前检查暂存区。\nexec cargo xtask gate\n",
    )
    .map_err(|e| e.to_string())?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&hook, fs::Permissions::from_mode(0o755)).map_err(|e| e.to_string())?;
    }
    let ok = Command::new("git")
        .args(["config", "core.hooksPath", ".githooks"])
        .current_dir(root)
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    if !ok {
        return Err("git config 失败：请确认当前目录是 git 仓库（先 git init）".into());
    }
    println!("已启用 .githooks/pre-commit（core.hooksPath = .githooks）");
    Ok(())
}

fn cmd_ci(root: &Path) -> Result<(), String> {
    if has_subcommand("fmt") {
        cargo_in(root, &["fmt", "--all", "--", "--check"])?;
    } else {
        println!("[ci] 没装 rustfmt，跳过格式检查（rustup component add rustfmt）");
    }
    cmd_check(root)?;
    if has_subcommand("clippy") {
        cargo_in(
            root,
            &[
                "clippy",
                "--workspace",
                "--all-targets",
                "--",
                "-D",
                "warnings",
            ],
        )?;
    } else {
        println!("[ci] 没装 clippy，跳过（rustup component add clippy）");
    }
    cargo_in(root, &["test", "--workspace"])
}

fn cargo_in(dir: &Path, args: &[&str]) -> Result<(), String> {
    let ok = Command::new(ws::cargo())
        .args(args)
        .current_dir(dir)
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    if ok {
        Ok(())
    } else {
        Err(format!("cargo {} 失败", args.join(" ")))
    }
}

fn has_subcommand(sub: &str) -> bool {
    Command::new(ws::cargo())
        .args([sub, "--version"])
        .output()
        .map(|o| o.status.success())
        .unwrap_or(false)
}

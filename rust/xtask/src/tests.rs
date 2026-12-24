//! 回归测试：把模板复制到临时目录，故意违规，确认门禁拦得住（每条对应一个修过的漏洞）。

use crate::{affected, check, gate, scaffold, ws};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{SystemTime, UNIX_EPOCH};

struct Sandbox {
    dir: PathBuf,
}

impl Sandbox {
    fn new(tag: &str) -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir =
            std::env::temp_dir().join(format!("ai-room-test-{tag}-{}-{nanos}", std::process::id()));
        let template = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap();
        copy_dir(template, &dir);
        Sandbox { dir }
    }
    fn path(&self, rel: &str) -> PathBuf {
        self.dir.join(rel)
    }
    fn read(&self, rel: &str) -> String {
        fs::read_to_string(self.path(rel)).unwrap()
    }
    fn write(&self, rel: &str, text: &str) {
        let p = self.path(rel);
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, text).unwrap();
    }
    fn append(&self, rel: &str, text: &str) {
        let old = self.read(rel);
        self.write(rel, &(old + text));
    }
    fn replace(&self, rel: &str, from: &str, to: &str) {
        let old = self.read(rel);
        assert!(old.contains(from), "{rel} 里没有 {from}");
        self.write(rel, &old.replace(from, to));
    }
    fn errors(&self) -> Vec<String> {
        let w = ws::load_at(&self.dir).unwrap();
        let facts = check::analyze_all(&w);
        check::check(&w, &facts, false).errors
    }
    fn git(&self, args: &[&str]) {
        let ok = Command::new("git")
            .args([
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@t",
                "-c",
                "core.autocrlf=false",
            ])
            .args(args)
            .current_dir(&self.dir)
            .output()
            .unwrap()
            .status
            .success();
        assert!(ok, "git {args:?} 失败");
    }
    fn git_repo(&self) {
        self.git(&["init", "-q"]);
        self.git(&["add", "-A"]);
        self.git(&["commit", "-q", "-m", "init"]);
    }
}

impl Drop for Sandbox {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}

fn copy_dir(from: &Path, to: &Path) {
    fs::create_dir_all(to).unwrap();
    for e in fs::read_dir(from).unwrap().flatten() {
        let name = e.file_name();
        if name == "target" || name == ".git" {
            continue;
        }
        let (src, dst) = (e.path(), to.join(&name));
        if src.is_dir() {
            copy_dir(&src, &dst);
        } else {
            fs::copy(&src, &dst).unwrap();
        }
    }
}

fn has(errors: &[String], needle: &str) -> bool {
    errors.iter().any(|e| e.contains(needle))
}

fn args(list: &[&str]) -> Vec<String> {
    list.iter().map(|s| s.to_string()).collect()
}

const MAIN: &str = "app/cli/src/main.rs";

#[test]
fn clean_template_passes() {
    let s = Sandbox::new("clean");
    assert_eq!(s.errors(), Vec::<String>::new());
}

// ── 1. #[path] / include! ──

#[test]
fn path_attr_with_spaces_is_blocked() {
    let s = Sandbox::new("path");
    s.append(
        MAIN,
        "\n#[ path = \"../../../core/pricing/src/calc.rs\" ]\nmod stolen;\n",
    );
    assert!(has(&s.errors(), "#[path]"));
}

#[test]
fn doc_comment_mentioning_path_is_fine() {
    let s = Sandbox::new("pathdoc");
    s.append(
        MAIN,
        "\n/// 这里禁止使用 #[path] 和 include!(\"../../x\")\nfn _doc() {}\n",
    );
    assert_eq!(s.errors(), Vec::<String>::new());
}

#[test]
fn include_of_other_room_is_blocked() {
    let s = Sandbox::new("include");
    s.append(
        MAIN,
        "\nmod stolen { include!(\"../../../core/pricing/src/error.rs\"); }\n",
    );
    assert!(has(&s.errors(), "指向本房间以外"));
}

#[test]
fn include_hidden_in_tests_dir_is_blocked() {
    let s = Sandbox::new("includetests");
    s.append(
        "core/pricing/tests/api.rs",
        "\n#[test]\nfn sneaky() { println!(\"{}\", include_str!(\"../../../app/cli/src/args.rs\")); }\n",
    );
    assert!(has(&s.errors(), "指向本房间以外"));
}

#[test]
fn include_inside_room_is_fine() {
    let s = Sandbox::new("includeok");
    s.write("app/cli/src/banner.txt", "hi");
    s.append(
        MAIN,
        "\nconst _BANNER: &str = include_str!(\"banner.txt\");\n",
    );
    assert_eq!(s.errors(), Vec::<String>::new());
}

// ── 3. 接口指纹 ──

#[test]
fn unexported_pub_item_does_not_need_doc_update() {
    let s = Sandbox::new("unexported");
    s.append(
        "core/pricing/src/calc.rs",
        "\n/// 内部工具。\npub fn helper(_a: u8) {}\n",
    );
    assert_eq!(s.errors(), Vec::<String>::new());
}

#[test]
fn bin_room_cli_change_needs_doc_update() {
    let s = Sandbox::new("bincli");
    s.replace("app/cli/src/args.rs", "\"--discount\"", "\"--rate\"");
    assert!(has(&s.errors(), "[A1 命令行入口] 对外接口变了"));
}

#[test]
fn exported_signature_change_needs_doc_update() {
    let s = Sandbox::new("sig");
    s.replace(
        "core/pricing/src/calc.rs",
        "pub fn rate(self) -> f64",
        "pub fn rate(self, _scale: u8) -> f64",
    );
    assert!(has(&s.errors(), "[C1 计价规则] 对外接口变了"));
}

// ── 4. dev 依赖分层、多行 members ──

#[test]
fn reverse_dev_dependency_is_blocked() {
    let s = Sandbox::new("devdep");
    scaffold::new_room(&s.dir, &args(&["app/web", "--id", "A2", "--title", "网页"])).unwrap();
    s.append(
        "core/pricing/Cargo.toml",
        "\n[dev-dependencies]\nweb.workspace = true\n",
    );
    assert!(has(&s.errors(), "反向依赖（dev/build 依赖）"));
}

#[test]
fn multiline_members_work_with_new_and_init() {
    let s = Sandbox::new("members");
    s.replace(
        "Cargo.toml",
        "members = [\"core/*\", \"app/*\", \"xtask\"]",
        "members = [\n    \"core/*\", # 核心\n    \"app/*\",\n    \"xtask\",\n]",
    );
    scaffold::init(&s.dir, &args(&["demo", "--clean"])).unwrap();
    assert!(!s.read("Cargo.toml").contains("\"core/*\""));
    scaffold::new_room(
        &s.dir,
        &args(&["core/auth", "--id", "C1", "--title", "认证"]),
    )
    .unwrap();
    let toml = s.read("Cargo.toml");
    assert!(
        toml.contains("members = [\n    \"core/*\",\n    \"xtask\",\n]"),
        "{toml}"
    );
    ws::load_at(&s.dir).unwrap();
}

// ── 2. 门禁只看暂存区，不偷偷 git add ──

#[test]
fn gate_checks_staged_snapshot_not_worktree() {
    let s = Sandbox::new("gatestaged");
    s.git_repo();
    gate(&s.dir, false).unwrap();
    // 工作区里有违规，但没暂存：不影响这次提交
    s.append(MAIN, "\n#[path = \"x.rs\"]\nmod x;\n");
    gate(&s.dir, false).unwrap();
    // 暂存之后就要拦
    s.git(&["add", MAIN]);
    assert!(gate(&s.dir, false).is_err());
}

#[test]
fn gate_blocks_stale_map_without_auto_staging() {
    let s = Sandbox::new("gatemap");
    s.git_repo();
    s.replace("core/pricing/Cargo.toml", "纯函数，不碰 IO。", "纯函数。");
    s.git(&["add", "-A"]);
    assert!(gate(&s.dir, false).is_err());
    let staged = Command::new("git")
        .args(["diff", "--cached", "--name-only"])
        .current_dir(&s.dir)
        .output()
        .unwrap();
    assert!(!String::from_utf8_lossy(&staged.stdout).contains("MAP.md"));
}

// ── 5. 密钥 ──

#[test]
fn staged_secret_is_blocked() {
    let s = Sandbox::new("secret");
    s.git_repo();
    s.write(
        "notes.txt",
        &format!("OPENAI_API_KEY=sk-{}\n", "Zq9Xw2Lm4Np6Rt8V".repeat(2)),
    );
    s.git(&["add", "notes.txt"]);
    let err = gate(&s.dir, false).unwrap_err();
    assert!(err.contains("未通过"));
}

#[test]
fn placeholder_key_and_ignored_env_are_fine() {
    let s = Sandbox::new("secretok");
    s.git_repo();
    s.write(
        ".env.example",
        "OPENAI_API_KEY=sk-your-key-goes-here-0000\n",
    );
    s.git(&["add", ".env.example"]);
    gate(&s.dir, false).unwrap();
}

#[test]
fn staged_env_file_is_blocked() {
    let s = Sandbox::new("envfile");
    s.git_repo();
    s.write(".env", "TOKEN=abc\n");
    s.git(&["add", "-f", ".env"]);
    assert!(gate(&s.dir, false).is_err());
}

// ── 6. 测试预算：测试不是保命符 ──

fn many_tests(n: usize) -> String {
    (0..n)
        .map(|i| format!("#[test]\nfn t{i}() {{\n    assert_eq!(1 + 1, 2);\n}}\n"))
        .collect()
}

#[test]
fn test_bloat_is_blocked() {
    let s = Sandbox::new("bloat");
    s.append("core/pricing/tests/api.rs", &many_tests(30));
    assert!(has(&s.errors(), "超出预算"));
}

#[test]
fn inline_test_modules_count_as_tests() {
    let s = Sandbox::new("inline");
    s.append(
        "core/pricing/src/calc.rs",
        &format!("\n#[cfg(test)]\nmod more {{\n{}}}\n", many_tests(30)),
    );
    let errs = s.errors();
    assert!(has(&errs, "超出预算"), "{errs:?}");
}

#[test]
fn cfg_test_module_file_counts_as_tests() {
    let s = Sandbox::new("modfile");
    s.append(
        "core/pricing/src/lib.rs",
        "\n#[cfg(test)]\nmod extra_tests;\n",
    );
    s.write("core/pricing/src/extra_tests.rs", &many_tests(30));
    assert!(has(&s.errors(), "超出预算"));
}

#[test]
fn test_ratio_needs_reason() {
    let s = Sandbox::new("ratio");
    s.append("core/pricing/tests/api.rs", &many_tests(30));
    s.replace(
        "core/pricing/Cargo.toml",
        "summary = \"校验金额和折扣",
        "test_ratio = 5.0\nsummary = \"校验金额和折扣",
    );
    let errs = s.errors();
    assert!(has(&errs, "test_ratio_reason"), "{errs:?}");
    assert!(!has(&errs, "超出预算"), "{errs:?}");
    s.replace(
        "core/pricing/Cargo.toml",
        "test_ratio = 5.0",
        "test_ratio = 5.0\ntest_ratio_reason = \"计价规则组合多，需要穷举\"",
    );
    assert_eq!(s.errors(), Vec::<String>::new());
}

// ── 7. 只测受影响的房间 ──

fn plan_for(s: &Sandbox, changed: &[&str]) -> affected::Plan {
    let w = ws::load_at(&s.dir).unwrap();
    let files: Vec<String> = changed.iter().map(|c| c.to_string()).collect();
    affected::plan(&w, &files)
}

#[test]
fn affected_follows_reverse_dependencies() {
    let s = Sandbox::new("affected");
    assert_eq!(
        plan_for(&s, &["core/pricing/src/calc.rs"]),
        affected::Plan::Crates(vec!["cli".into(), "pricing".into()])
    );
    assert_eq!(
        plan_for(&s, &["app/cli/src/args.rs"]),
        affected::Plan::Crates(vec!["cli".into()])
    );
    assert_eq!(
        plan_for(&s, &["README.md", "AGENTS.md"]),
        affected::Plan::Nothing
    );
    assert!(matches!(
        plan_for(&s, &["Cargo.lock"]),
        affected::Plan::All(_)
    ));
    assert_eq!(
        plan_for(&s, &["xtask/src/api.rs"]),
        affected::Plan::Crates(vec!["xtask".into()])
    );
}

#[test]
fn affected_reads_git_changes() {
    let s = Sandbox::new("affectedgit");
    s.git_repo();
    assert_eq!(
        affected::changed_files(&s.dir, None).unwrap(),
        Vec::<String>::new()
    );
    s.append("app/cli/src/render.rs", "\n");
    s.write("app/cli/src/new_file.rs", "");
    assert_eq!(
        affected::changed_files(&s.dir, None).unwrap(),
        vec![
            "app/cli/src/new_file.rs".to_string(),
            "app/cli/src/render.rs".to_string()
        ]
    );
}

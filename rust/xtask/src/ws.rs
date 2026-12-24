//! 读取 `cargo metadata`，把工作区里的 crate 认成房间。

use serde_json::Value;
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::Command;

pub struct Config {
    pub project: String,
    pub layers: Vec<String>,
    pub labels: BTreeMap<String, String>,
    pub max_doc_chars: usize,
    pub max_doc_bytes: usize,
    pub max_room_lines: usize,
    /// 测试预算：测试行数 ≤ 正式代码行数 × 这个倍数（房间可用 test_ratio + 理由单独放宽）。
    pub max_test_ratio: f64,
    /// 测试预算保底行数：小房间也能写几个像样的用例。
    pub min_test_budget: usize,
}

pub struct Room {
    pub crate_name: String,
    pub layer: String,
    /// 相对仓库根目录的路径，如 `core/pricing`。
    pub rel: String,
    pub dir: PathBuf,
    /// `[package.metadata.room]`，缺失时为 Null。
    pub meta: Value,
    pub lib_src: Option<PathBuf>,
    pub has_bin: bool,
    /// 普通依赖里的本地 path 依赖（crate 名）。
    pub dep_crates: Vec<String>,
    /// dev / build 依赖里的本地 path 依赖：同样受分层约束。
    pub dev_dep_crates: Vec<String>,
}

impl Room {
    pub fn field(&self, key: &str) -> &str {
        self.meta
            .get(key)
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
    }
    pub fn id(&self) -> &str {
        self.field("id")
    }
    pub fn title(&self) -> &str {
        match self.field("title") {
            "" => &self.crate_name,
            t => t,
        }
    }
    pub fn tag(&self) -> String {
        let id = if self.id().is_empty() { "?" } else { self.id() };
        format!("[{id} {}]", self.title())
    }
    /// metadata.room.interface：算作对外接口的文件（相对房间目录）。
    pub fn interface(&self) -> Vec<String> {
        self.meta["interface"]
            .as_array()
            .map(|a| {
                a.iter()
                    .filter_map(|x| x.as_str().map(String::from))
                    .collect()
            })
            .unwrap_or_default()
    }
}

pub struct Workspace {
    pub root: PathBuf,
    pub config: Config,
    pub rooms: Vec<Room>,
}

impl Workspace {
    pub fn room_by_crate(&self, name: &str) -> Option<&Room> {
        self.rooms.iter().find(|r| r.crate_name == name)
    }
    pub fn layer_index(&self, layer: &str) -> usize {
        self.config
            .layers
            .iter()
            .position(|l| l == layer)
            .unwrap_or(usize::MAX)
    }
}

/// 仓库根目录：按当前目录找所属工作区（不依赖编译期路径，复制/共享 target 也不会认错仓库）。
pub fn root() -> PathBuf {
    let out = Command::new(cargo())
        .args(["locate-project", "--workspace", "--message-format", "plain"])
        .output();
    if let Ok(o) = out
        && o.status.success()
        && let Some(dir) = PathBuf::from(String::from_utf8_lossy(&o.stdout).trim()).parent()
    {
        return dir.to_path_buf();
    }
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("xtask 必须位于仓库根目录下")
        .to_path_buf()
}

pub fn cargo() -> String {
    std::env::var("CARGO").unwrap_or_else(|_| "cargo".into())
}

/// 读取指定目录的工作区（提交门禁用它检查暂存区快照）。
pub fn load_at(dir: &Path) -> Result<Workspace, String> {
    let out = Command::new(cargo())
        .args(["metadata", "--format-version", "1", "--no-deps"])
        .current_dir(dir)
        .output()
        .map_err(|e| format!("无法运行 cargo metadata：{e}"))?;
    if !out.status.success() {
        return Err(format!(
            "cargo metadata 失败：\n{}",
            String::from_utf8_lossy(&out.stderr)
        ));
    }
    let v: Value = serde_json::from_slice(&out.stdout).map_err(|e| e.to_string())?;
    let root = PathBuf::from(v["workspace_root"].as_str().unwrap_or_default());

    let c = &v["metadata"]["rooms"];
    let layers: Vec<String> = c["layers"]
        .as_array()
        .map(|a| {
            a.iter()
                .filter_map(|x| x.as_str().map(String::from))
                .collect()
        })
        .unwrap_or_default();
    if layers.is_empty() {
        return Err("根 Cargo.toml 缺少 [workspace.metadata.rooms] 的 layers".into());
    }
    let labels = c["layer_labels"]
        .as_object()
        .map(|o| {
            o.iter()
                .map(|(k, v)| (k.clone(), v.as_str().unwrap_or("").to_string()))
                .collect()
        })
        .unwrap_or_default();
    let num = |k: &str, d: usize| c[k].as_u64().map(|n| n as usize).unwrap_or(d);
    let config = Config {
        project: c["project"].as_str().unwrap_or("project").to_string(),
        layers,
        labels,
        max_doc_chars: num("max_doc_chars", 600),
        max_doc_bytes: num("max_doc_bytes", 2048),
        max_room_lines: num("max_room_lines", 1200),
        max_test_ratio: c["max_test_ratio"].as_f64().unwrap_or(1.0),
        min_test_budget: num("min_test_budget", 80),
    };

    let mut rooms = Vec::new();
    for p in v["packages"].as_array().into_iter().flatten() {
        let manifest = PathBuf::from(p["manifest_path"].as_str().unwrap_or_default());
        let Some(dir) = manifest.parent().map(Path::to_path_buf) else {
            continue;
        };
        let Ok(rel) = dir.strip_prefix(&root) else {
            continue;
        };
        let rel = rel.to_string_lossy().replace('\\', "/");
        let layer = rel.split('/').next().unwrap_or("").to_string();
        if !config.layers.contains(&layer) {
            continue; // xtask 等工具 crate 不算房间
        }
        let mut lib_src = None;
        let mut has_bin = false;
        for t in p["targets"].as_array().into_iter().flatten() {
            let kinds: Vec<&str> = t["kind"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .collect();
            if kinds
                .iter()
                .any(|k| matches!(*k, "lib" | "rlib" | "proc-macro"))
            {
                lib_src = t["src_path"].as_str().map(PathBuf::from);
            }
            if kinds.contains(&"bin") {
                has_bin = true;
            }
        }
        let path_deps = |want_normal: bool| -> Vec<String> {
            p["dependencies"]
                .as_array()
                .into_iter()
                .flatten()
                .filter(|d| d["path"].is_string() && d["kind"].is_null() == want_normal)
                .filter_map(|d| d["name"].as_str().map(String::from))
                .collect()
        };
        let dep_crates = path_deps(true);
        let dev_dep_crates = path_deps(false);
        rooms.push(Room {
            crate_name: p["name"].as_str().unwrap_or_default().to_string(),
            layer,
            rel,
            dir,
            meta: p["metadata"]["room"].clone(),
            lib_src,
            has_bin,
            dep_crates,
            dev_dep_crates,
        });
    }
    let order = |r: &Room| config.layers.iter().position(|l| *l == r.layer);
    rooms.sort_by(|a, b| {
        order(a)
            .cmp(&order(b))
            .then_with(|| a.id().cmp(b.id()))
            .then_with(|| a.crate_name.cmp(&b.crate_name))
    });
    Ok(Workspace {
        root,
        config,
        rooms,
    })
}

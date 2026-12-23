//! 体检：逐间房收集事实，再按规则判定阻断 / 黄灯。

use crate::api;
use crate::map;
use crate::secrets;
use crate::ws::{Room, Workspace};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::fs;
use std::path::Path;

/// 模板占位词：出现在 ROOM.md 或 metadata 里就说明还没写完。
pub const PLACEHOLDER: &str = "待填写";
pub const LOCK_FILE: &str = "rooms.lock";
pub const MAP_FILE: &str = "MAP.md";

#[derive(Default)]
pub struct Facts {
    pub lines: usize,
    pub exports: Vec<String>,
    /// 对外接口指纹；纯可执行房间为空。
    pub api: String,
    pub doc: Option<String>,
    pub errors: Vec<String>,
    pub warnings: Vec<String>,
}

impl Facts {
    pub fn doc_hash(&self) -> String {
        let compact: String = self
            .doc
            .as_deref()
            .unwrap_or("")
            .chars()
            .filter(|c| !c.is_whitespace())
            .collect();
        api::fnv(&compact)
    }
}

pub fn analyze(ws: &Workspace, room: &Room) -> Facts {
    let mut f = Facts::default();
    let src_dir = room.dir.join("src");
    let mut parsed = Vec::new(); // 只收 src/ 里的文件，用来算接口指纹
    // 整间房都扫（src/、tests/、benches/、examples/、build.rs），越界引用哪里都不行
    for path in api::rs_files(&room.dir) {
        let shown = rel(&ws.root, &path);
        let text = match fs::read_to_string(&path) {
            Ok(t) => t,
            Err(e) => {
                f.errors.push(format!("读不了 {shown}：{e}"));
                continue;
            }
        };
        let in_src = path.starts_with(&src_dir);
        if in_src {
            f.lines += text.lines().count();
        }
        for v in api::boundary_violations(&text, &path, &room.dir) {
            f.errors.push(format!("{shown} {v}"));
        }
        match syn::parse_file(&text) {
            Ok(file) if in_src => parsed.push((path, file)),
            Ok(_) => {}
            Err(e) => f.errors.push(format!("{shown} 语法错误：{e}")),
        }
    }

    // 声明为接口的文件（比如命令行参数定义）：整份计入指纹
    let mut interface = Vec::new();
    let room_root = api::normalize(&room.dir);
    for p in room.interface() {
        let path = api::normalize(&room.dir.join(&p));
        if !path.starts_with(&room_root) {
            f.errors
                .push(format!("metadata.room.interface 里的 `{p}` 指向了房间以外"));
            continue;
        }
        match fs::read_to_string(&path).map(|t| syn::parse_file(&t)) {
            Ok(Ok(file)) => interface.push(api::file_tokens(&file)),
            Ok(Err(e)) => f
                .errors
                .push(format!("metadata.room.interface 里的 `{p}` 语法错误：{e}")),
            Err(_) => f
                .errors
                .push(format!("metadata.room.interface 里的 `{p}` 不存在")),
        }
    }

    let mut lib_file = None;
    if let Some(lib) = &room.lib_src {
        let lib = fs::canonicalize(lib).unwrap_or_else(|_| lib.clone());
        lib_file = parsed
            .iter()
            .find(|(p, _)| fs::canonicalize(p).is_ok_and(|p| p == lib))
            .map(|(_, file)| file);
        if let Some(file) = lib_file {
            f.exports = api::exports(file);
            let (e, w) = api::facade_rules(file);
            f.errors.extend(e);
            f.warnings.extend(w);
        }
    } else if room.has_bin && interface.is_empty() {
        f.warnings.push(
            "可执行房间建议在 metadata.room 写 interface = [\"src/args.rs\"]（定义命令行参数的文件），参数变了才会提醒更新 ROOM.md"
                .into(),
        );
    }
    if room.lib_src.is_some() || !interface.is_empty() {
        let files: Vec<&syn::File> = parsed.iter().map(|(_, file)| file).collect();
        f.api = api::fingerprint(lib_file, &files, &interface);
    }
    f.doc = fs::read_to_string(room.dir.join("ROOM.md")).ok();
    f
}

pub fn analyze_all(ws: &Workspace) -> Vec<Facts> {
    ws.rooms.iter().map(|r| analyze(ws, r)).collect()
}

pub struct Report {
    pub errors: Vec<String>,
    pub warnings: Vec<String>,
}

/// `use_git`：在真实工作区里用 git 列文件（跳过已忽略的本地 .env）；暂存区快照里传 false。
pub fn check(ws: &Workspace, facts: &[Facts], use_git: bool) -> Report {
    let cfg = &ws.config;
    let mut errors = Vec::new();
    let mut warnings = Vec::new();
    let mut seen_ids: BTreeMap<String, String> = BTreeMap::new();
    let lock = read_lock(&ws.root);

    for (room, f) in ws.rooms.iter().zip(facts) {
        let tag = room.tag();
        errors.extend(f.errors.iter().map(|e| format!("{tag} {e}")));
        warnings.extend(f.warnings.iter().map(|w| format!("{tag} {w}")));

        // 1. 房间护照：[package.metadata.room]
        if room.meta.is_null() {
            errors.push(format!("{tag} Cargo.toml 缺少 [package.metadata.room]"));
            continue;
        }
        for key in ["id", "title", "summary"] {
            if room.field(key).is_empty() {
                errors.push(format!("{tag} metadata.room.{key} 不能为空"));
            }
        }
        let id = room.id();
        if !id.is_empty() {
            let ok = id.len() <= 8
                && id.starts_with(|c: char| c.is_ascii_uppercase())
                && id.chars().all(|c| c.is_ascii_alphanumeric());
            if !ok {
                errors.push(format!(
                    "{tag} 房间编号 `{id}` 请用大写字母开头的短编号，如 C2、A1"
                ));
            }
            if let Some(other) = seen_ids.insert(id.to_string(), room.rel.clone()) {
                errors.push(format!("{tag} 房间编号 `{id}` 和 {other} 重复"));
            }
        }
        for key in ["why", "owns", "not_owns"] {
            let v = room.meta["division"][key].as_str().unwrap_or("").trim();
            if v.is_empty() {
                errors.push(format!(
                    "{tag} metadata.room.division.{key} 未填写（why=为什么单独拆 / owns=负责什么 / not_owns=不负责什么）"
                ));
            }
        }
        if room.meta.to_string().contains(PLACEHOLDER) {
            errors.push(format!(
                "{tag} Cargo.toml 的房间护照还有「{PLACEHOLDER}」，请写完"
            ));
        }

        // 2. 速读卡 ROOM.md
        match &f.doc {
            None => errors.push(format!("{tag} 缺少 ROOM.md")),
            Some(doc) => {
                let chars = doc.chars().filter(|c| !c.is_whitespace()).count();
                if chars == 0 {
                    errors.push(format!("{tag} ROOM.md 是空的"));
                }
                if chars > cfg.max_doc_chars || doc.len() > cfg.max_doc_bytes {
                    errors.push(format!(
                        "{tag} ROOM.md 太长（{chars} 字 / {} B，上限 {} 字 / {} B），请精简成速读卡",
                        doc.len(),
                        cfg.max_doc_chars,
                        cfg.max_doc_bytes
                    ));
                }
                if doc.contains(PLACEHOLDER) {
                    errors.push(format!(
                        "{tag} ROOM.md 还是模板（含「{PLACEHOLDER}」），请写完四段"
                    ));
                }
            }
        }

        // 3. 依赖方向（跨房引用本身由编译器把关：没写进 Cargo.toml 的房间根本用不了）
        //    dev / build 依赖同样算：测试里反向依赖上层，一样会把层次搞乱
        let mine = ws.layer_index(&room.layer);
        let all_deps = room.dep_crates.iter().map(|d| (d, "")).chain(
            room.dev_dep_crates
                .iter()
                .map(|d| (d, "（dev/build 依赖）")),
        );
        for (dep, note) in all_deps {
            if let Some(d) = ws.room_by_crate(dep)
                && ws.layer_index(&d.layer) < mine
            {
                errors.push(format!(
                    "{tag} 反向依赖{note}：`{}` 层不能依赖 `{}` 层的 {}（方向见根 Cargo.toml 的 layers）",
                    room.layer,
                    d.layer,
                    d.tag()
                ));
            }
        }

        // 4. 体量黄灯
        if f.lines > cfg.max_room_lines && room.field("waive_size").is_empty() {
            warnings.push(format!(
                "{tag} src/ 已有 {} 行（> {}）：考虑按职责拆房；确属高内聚可在 metadata.room 写 waive_size = \"理由\"",
                f.lines, cfg.max_room_lines
            ));
        }

        // 5. 接口变了，速读卡必须跟上
        match lock.get(id) {
            None => errors.push(format!(
                "{tag} 新房间还没登记：写好 ROOM.md 后运行 cargo xtask lock"
            )),
            Some((api0, doc0)) => {
                let api_changed = *api0 != f.api;
                let doc_changed = *doc0 != f.doc_hash();
                if api_changed && !doc_changed {
                    errors.push(format!(
                        "{tag} 对外接口变了，但 ROOM.md 没动：先更新速读卡，再运行 cargo xtask lock"
                    ));
                } else if api_changed {
                    errors.push(format!(
                        "{tag} 对外接口和 ROOM.md 都改了：确认速读卡准确后运行 cargo xtask lock"
                    ));
                } else if doc_changed {
                    warnings.push(format!(
                        "{tag} ROOM.md 改了：运行 cargo xtask lock 同步登记"
                    ));
                }
            }
        }
    }

    for id in lock.keys() {
        if !seen_ids.contains_key(id) {
            warnings.push(format!(
                "{LOCK_FILE} 里的 {id} 已不存在：运行 cargo xtask lock 清理"
            ));
        }
    }

    // 6. MAP.md 必须是最新的
    let want = map::render(ws, facts);
    let have = fs::read_to_string(ws.root.join(MAP_FILE))
        .unwrap_or_default()
        .replace("\r\n", "\n");
    if want != have {
        errors.push(format!(
            "{MAP_FILE} 过期：运行 cargo xtask map，并把 {MAP_FILE} 一起提交"
        ));
    }

    // 7. 密钥：真 Key 和密钥文件不准进仓库
    errors.extend(secrets::scan(&ws.root, use_git));

    Report { errors, warnings }
}

pub fn read_lock(root: &Path) -> BTreeMap<String, (String, String)> {
    let Ok(text) = fs::read_to_string(root.join(LOCK_FILE)) else {
        return BTreeMap::new();
    };
    let v: Value = serde_json::from_str(&text).unwrap_or(Value::Null);
    v.as_object()
        .map(|o| {
            o.iter()
                .map(|(k, e)| {
                    let s = |key: &str| e[key].as_str().unwrap_or("").to_string();
                    (k.clone(), (s("api"), s("doc")))
                })
                .collect()
        })
        .unwrap_or_default()
}

pub fn write_lock(root: &Path, entries: &BTreeMap<String, (String, String)>) -> Result<(), String> {
    let obj: serde_json::Map<String, Value> = entries
        .iter()
        .map(|(k, (a, d))| (k.clone(), json!({ "api": a, "doc": d })))
        .collect();
    let text = serde_json::to_string_pretty(&Value::Object(obj)).map_err(|e| e.to_string())? + "\n";
    fs::write(root.join(LOCK_FILE), text).map_err(|e| e.to_string())
}

pub fn rel(root: &Path, p: &Path) -> String {
    p.strip_prefix(root)
        .unwrap_or(p)
        .to_string_lossy()
        .replace('\\', "/")
}

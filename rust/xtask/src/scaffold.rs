//! 脚手架：cargo xtask new / init。

use crate::check::{self, PLACEHOLDER};
use crate::ws;
use std::fs;

const RESERVED: &[&str] = &[
    "core",
    "std",
    "alloc",
    "test",
    "proc_macro",
    "xtask",
    "self",
    "crate",
    "super",
];

const CARGO_TOML: &str = r#"[package]
name = "{NAME}"
version.workspace = true
edition.workspace = true
publish.workspace = true

[package.metadata.room]
id = "{ID}"
title = "{TITLE}"
summary = "{SUMMARY}"

[package.metadata.room.division]
why = "{P}：为什么要单独拆成一间房"
owns = "{P}：这间房负责什么"
not_owns = "{P}：哪些事归相邻房间"

[dependencies]
# 要用别的房间：写 `<crate名>.workspace = true`。没写在这里的房间，编译器不让用。

[lints]
workspace = true
"#;

const LIB_RS: &str = r#"//! {ID} {TITLE} · 对外大门：只放私有 `mod` 和 `pub use`。

mod imp;

pub use imp::run;
"#;

const IMP_RS: &str = r#"//! {ID} {TITLE} · 内部实现。

/// 本房的对外能力（换成真正的函数和类型）。
pub fn run() -> Result<(), String> {
    Err("{ID} {TITLE}：还没实现".into())
}
"#;

const API_TEST: &str = r#"//! 只通过公开接口测试 {ID}（集成测试天然看不到私有模块）。

#[test]
fn public_api_is_reachable() {
    assert!({NAME}::run().is_err());
}
"#;

const MAIN_RS: &str = r#"//! {ID} {TITLE} · 可执行入口：解析输入 ──▶ 调用其他房间 ──▶ 输出。

fn main() {
    println!("{ID} {TITLE}：还没实现");
}
"#;

const ROOM_MD: &str = r#"# {ID} {TITLE}

<!-- {P}：按下面四段写完，然后删掉这一行 -->

**一句话职责**：

**流程**：输入 ──▶ 处理 ──▶ 输出

**例子**：拿本项目的真实数据走一遍。

**边界与雷区**：出错或遇到边界值时会怎样。
"#;

fn fill(t: &str, name: &str, id: &str, title: &str, summary: &str) -> String {
    t.replace("{NAME}", name)
        .replace("{ID}", id)
        .replace("{TITLE}", title)
        .replace("{SUMMARY}", summary)
        .replace("{P}", PLACEHOLDER)
}

/// 改写根 Cargo.toml 里单行的 `members = [...]`。
fn edit_members(text: &str, mut f: impl FnMut(&mut Vec<String>)) -> Result<String, String> {
    let mut out = Vec::new();
    let mut done = false;
    for line in text.lines() {
        let t = line.trim_start();
        if !done && t.starts_with("members") && t.contains('[') && t.contains(']') {
            let inner = &t[t.find('[').unwrap() + 1..t.rfind(']').unwrap()];
            let mut m: Vec<String> = inner
                .split(',')
                .map(|s| s.trim().trim_matches('"').to_string())
                .filter(|s| !s.is_empty())
                .collect();
            f(&mut m);
            let list: Vec<String> = m.iter().map(|s| format!("\"{s}\"")).collect();
            out.push(format!("members = [{}]", list.join(", ")));
            done = true;
        } else {
            out.push(line.to_string());
        }
    }
    if !done {
        return Err("根 Cargo.toml 里没找到单行的 `members = [...]`".into());
    }
    Ok(out.join("\n") + "\n")
}

fn toml_str(s: &str) -> String {
    s.replace('\\', "\\\\").replace('"', "\\\"")
}

pub fn new_room(args: &[String]) -> Result<(), String> {
    const USAGE: &str = "用法：cargo xtask new <层>/<名字> --id <编号> --title <中文名> [--summary <一句话>] [--bin]";
    let (mut spec, mut id, mut title, mut summary, mut bin) = (None, None, None, None, false);
    let mut it = args.iter();
    while let Some(a) = it.next() {
        match a.as_str() {
            "--id" => id = it.next().cloned(),
            "--title" => title = it.next().cloned(),
            "--summary" => summary = it.next().cloned(),
            "--bin" => bin = true,
            s if !s.starts_with("--") && spec.is_none() => spec = Some(s.to_string()),
            other => return Err(format!("看不懂的参数：{other}\n{USAGE}")),
        }
    }
    let (Some(spec), Some(id), Some(title)) = (spec, id, title) else {
        return Err(USAGE.into());
    };
    let (layer, name) = spec.split_once('/').ok_or(USAGE)?;
    let summary = summary.unwrap_or_else(|| format!("{PLACEHOLDER}：一句话说明本房负责什么。"));

    let w = ws::load()?;
    if !w.config.layers.iter().any(|l| l == layer) {
        return Err(format!(
            "层 `{layer}` 不在根 Cargo.toml 的 layers 里（现有：{}）。新加一层：把它写进 layers，并在 workspace.members 加上 \"{layer}/*\"",
            w.config.layers.join(", ")
        ));
    }
    let name_ok = name.starts_with(|c: char| c.is_ascii_lowercase())
        && name
            .chars()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_');
    if !name_ok || RESERVED.contains(&name) {
        return Err(format!(
            "房间名 `{name}` 不合适：用小写字母开头的 snake_case，且别和 core/std 等重名"
        ));
    }
    if w.room_by_crate(name).is_some() {
        return Err(format!("已经有叫 `{name}` 的房间了（crate 名全仓唯一）"));
    }
    let id_ok = id.len() <= 8
        && id.starts_with(|c: char| c.is_ascii_uppercase())
        && id.chars().all(|c| c.is_ascii_alphanumeric());
    if !id_ok {
        return Err(format!(
            "房间编号 `{id}` 请用大写字母开头的短编号，如 C2、A1"
        ));
    }
    if let Some(r) = w.rooms.iter().find(|r| r.id() == id) {
        return Err(format!("房间编号 `{id}` 已被 {} 使用", r.rel));
    }
    let root_toml_path = w.root.join("Cargo.toml");
    let glob = format!("{layer}/*");
    let root_toml = edit_members(
        &fs::read_to_string(&root_toml_path).map_err(|e| e.to_string())?,
        |m| {
            if !m.contains(&glob) {
                let at = m.iter().position(|x| x == "xtask").unwrap_or(m.len());
                m.insert(at, glob.clone());
            }
        },
    )?;
    let dir = w.root.join(layer).join(name);
    if dir.exists() {
        return Err(format!("{} 已存在", check::rel(&w.root, &dir)));
    }

    let (t, s) = (toml_str(&title), toml_str(&summary));
    let f = |tpl: &str| fill(tpl, name, &id, &t, &s);
    let write = |rel: &str, body: String| -> Result<(), String> {
        let p = dir.join(rel);
        fs::create_dir_all(p.parent().unwrap()).map_err(|e| e.to_string())?;
        fs::write(&p, body).map_err(|e| e.to_string())
    };
    write("Cargo.toml", f(CARGO_TOML))?;
    write("ROOM.md", fill(ROOM_MD, name, &id, &title, &summary))?;
    if bin {
        write("src/main.rs", fill(MAIN_RS, name, &id, &title, &summary))?;
    } else {
        write("src/lib.rs", fill(LIB_RS, name, &id, &title, &summary))?;
        write("src/imp.rs", fill(IMP_RS, name, &id, &title, &summary))?;
        write("tests/api.rs", fill(API_TEST, name, &id, &title, &summary))?;
    }
    let mut root_toml = root_toml;
    if !bin {
        let line = format!("{name} = {{ path = \"{layer}/{name}\" }}\n");
        match root_toml.find("# rooms:end") {
            Some(pos) => root_toml.insert_str(pos, &line),
            None => println!(
                "提示：根 Cargo.toml 没找到 `# rooms:end` 标记，请手动在 [workspace.dependencies] 加：{line}"
            ),
        }
    }
    fs::write(&root_toml_path, root_toml).map_err(|e| e.to_string())?;

    crate::cmd_map()?;
    let shown = format!("{layer}/{name}");
    println!("已创建 {id} {title}（{shown}）。接下来：");
    println!(
        "  1. 写 {shown}/Cargo.toml 的 summary 和 division，写 {shown}/ROOM.md（删掉「{PLACEHOLDER}」）"
    );
    println!(
        "  2. 在 src/ 里写实现；要用别的房间就在 [dependencies] 加 `<crate名>.workspace = true`"
    );
    println!("  3. cargo xtask lock  # 登记接口指纹");
    println!("  4. cargo xtask check");
    Ok(())
}

/// 从模板开新项目：改名，可选删掉示例房间。
pub fn init(args: &[String]) -> Result<(), String> {
    const USAGE: &str =
        "用法：cargo xtask init <项目名> [--clean]   （--clean 会删掉示例房间 C1、A1）";
    let name = args.iter().find(|a| !a.starts_with("--")).ok_or(USAGE)?;
    let clean = args.iter().any(|a| a == "--clean");
    let root = ws::root();
    let path = root.join("Cargo.toml");
    let text = fs::read_to_string(&path).map_err(|e| e.to_string())?;
    // 删掉的层目录不存在时，`core/*` 这样的 glob 会让 cargo 报错，所以一起从 members 里拿掉。
    // 之后 cargo xtask new 会自动把需要的 glob 加回来。
    let text = if clean {
        edit_members(&text, |m| m.retain(|x| !(x == "core/*" || x == "app/*")))?
    } else {
        text
    };
    let mut out: Vec<String> = Vec::new();
    for line in text.lines() {
        if line.trim_start().starts_with("project = ") {
            out.push(format!("project = \"{}\"", toml_str(name)));
        } else if clean
            && line
                .trim_start()
                .starts_with("pricing = { path = \"core/pricing\" }")
        {
            continue;
        } else {
            out.push(line.to_string());
        }
    }
    fs::write(&path, out.join("\n") + "\n").map_err(|e| e.to_string())?;
    if clean {
        for d in ["core/pricing", "app/cli"] {
            let p = root.join(d);
            if p.exists() {
                fs::remove_dir_all(&p).map_err(|e| format!("删除 {d} 失败：{e}"))?;
            }
        }
        let _ = fs::remove_file(root.join(check::LOCK_FILE));
    }
    crate::cmd_map()?;
    println!(
        "项目已命名为 `{name}`{}。",
        if clean {
            "，示例房间已删除"
        } else {
            ""
        }
    );
    println!("下一步：cargo xtask new core/<名字> --id C1 --title <中文名>");
    Ok(())
}

//! 密钥扫描：拦住真 Key 和密钥文件（不依赖正则库，手写匹配）。

use std::path::{Path, PathBuf};
use std::process::Command;

/// 含这些词的视为占位符，不报。
const PLACEHOLDERS: &[&str] = &[
    "your",
    "example",
    "placeholder",
    "dummy",
    "xxxx",
    "fake",
    "redacted",
    "sample",
    "changeme",
];
const SKIP_DIRS: &[&str] = &[
    ".git",
    "target",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
];
const MAX_BYTES: u64 = 1024 * 1024;

struct Rule {
    label: &'static str,
    prefix: &'static str,
    min: usize,
    /// Some(n)：后缀必须正好 n 个字符。
    exact: Option<usize>,
    class: fn(char) -> bool,
}

fn key_char(c: char) -> bool {
    c.is_ascii_alphanumeric() || c == '_' || c == '-'
}
fn alnum(c: char) -> bool {
    c.is_ascii_alphanumeric()
}
fn word(c: char) -> bool {
    c.is_ascii_alphanumeric() || c == '_'
}
fn upper_digit(c: char) -> bool {
    c.is_ascii_uppercase() || c.is_ascii_digit()
}

const RULES: &[Rule] = &[
    Rule {
        label: "sk- 开头的 API Key（OpenAI / Anthropic 等）",
        prefix: "sk-",
        min: 20,
        exact: None,
        class: key_char,
    },
    Rule {
        label: "GitHub Token",
        prefix: "ghp_",
        min: 36,
        exact: Some(36),
        class: alnum,
    },
    Rule {
        label: "GitHub Token",
        prefix: "gho_",
        min: 36,
        exact: Some(36),
        class: alnum,
    },
    Rule {
        label: "GitHub Token",
        prefix: "ghu_",
        min: 36,
        exact: Some(36),
        class: alnum,
    },
    Rule {
        label: "GitHub Token",
        prefix: "ghs_",
        min: 36,
        exact: Some(36),
        class: alnum,
    },
    Rule {
        label: "GitHub Token",
        prefix: "ghr_",
        min: 36,
        exact: Some(36),
        class: alnum,
    },
    Rule {
        label: "GitHub 细粒度 Token",
        prefix: "github_pat_",
        min: 22,
        exact: None,
        class: word,
    },
    Rule {
        label: "AWS Access Key",
        prefix: "AKIA",
        min: 16,
        exact: Some(16),
        class: upper_digit,
    },
    Rule {
        label: "Google API Key",
        prefix: "AIza",
        min: 35,
        exact: Some(35),
        class: key_char,
    },
    Rule {
        label: "Slack Token",
        prefix: "xoxb-",
        min: 10,
        exact: None,
        class: key_char,
    },
    Rule {
        label: "Slack Token",
        prefix: "xoxp-",
        min: 10,
        exact: None,
        class: key_char,
    },
    Rule {
        label: "Slack Token",
        prefix: "xoxa-",
        min: 10,
        exact: None,
        class: key_char,
    },
];

/// 文本里疑似真实密钥的位置：(标签, 打码后的片段)。
pub fn find_in_text(text: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    for rule in RULES {
        let mut from = 0;
        while let Some(pos) = text[from..].find(rule.prefix) {
            let start = from + pos;
            from = start + rule.prefix.len();
            if text[..start].chars().next_back().is_some_and(key_char) {
                continue; // 前面连着别的字符，比如 task-xxx，不是 Key 的开头
            }
            let run: String = text[from..]
                .chars()
                .take_while(|&c| (rule.class)(c))
                .collect();
            let n = run.chars().count();
            let ok = match rule.exact {
                Some(e) => n == e,
                None => n >= rule.min,
            };
            if !ok {
                continue;
            }
            let token = format!("{}{run}", rule.prefix);
            let lower = token.to_ascii_lowercase();
            if PLACEHOLDERS.iter().any(|p| lower.contains(p)) {
                continue;
            }
            let shown: String = token.chars().take(rule.prefix.len() + 4).collect();
            out.push((rule.label.to_string(), format!("{shown}…")));
        }
    }
    // 拆开写，免得本文件自己被当成私钥
    const HEAD: &str = concat!("-----", "BEGIN");
    const TAIL: &str = concat!("PRIVATE KEY", "-----");
    for line in text.lines() {
        if line.contains(HEAD) && line.contains(TAIL) {
            out.push(("私钥".into(), "BEGIN … PRIVATE KEY".into()));
            break;
        }
    }
    out
}

/// 不该进仓库的文件名：.env、私钥、证书。
pub fn forbidden_name(rel: &str) -> bool {
    let name = rel.rsplit('/').next().unwrap_or(rel).to_ascii_lowercase();
    let env_ok = [".env.example", ".env.sample", ".env.template"];
    let env_file = (name == ".env" || name.starts_with(".env.") || name.ends_with(".env"))
        && !env_ok.contains(&name.as_str());
    env_file
        || [".pem", ".key", ".p12", ".pfx"]
            .iter()
            .any(|e| name.ends_with(e))
        || ["id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"].contains(&name.as_str())
}

/// 扫描目录。`use_git = true` 时用 `git ls-files` 列文件（跳过被 .gitignore 忽略的本地文件）。
pub fn scan(root: &Path, use_git: bool) -> Vec<String> {
    let files = if use_git { git_files(root) } else { None }.unwrap_or_else(|| walk(root));
    let mut out = Vec::new();
    for path in files {
        let rel = path
            .strip_prefix(root)
            .unwrap_or(&path)
            .to_string_lossy()
            .replace('\\', "/");
        if forbidden_name(&rel) {
            out.push(format!(
                "{rel} 是密钥 / 环境变量文件，不要提交（模板请命名为 .env.example）"
            ));
            continue;
        }
        if path.metadata().map(|m| m.len() > MAX_BYTES).unwrap_or(true) {
            continue;
        }
        let Ok(bytes) = std::fs::read(&path) else {
            continue;
        };
        if bytes.contains(&0) {
            continue; // 二进制文件
        }
        for (label, shown) in find_in_text(&String::from_utf8_lossy(&bytes)) {
            out.push(format!(
                "{rel} 疑似包含真实{label}（{shown}），请移出仓库，改用环境变量"
            ));
        }
    }
    out
}

fn git_files(root: &Path) -> Option<Vec<PathBuf>> {
    let out = Command::new("git")
        .args([
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
        ])
        .current_dir(root)
        .output()
        .ok()?;
    if !out.status.success() {
        return None;
    }
    let mut files: Vec<PathBuf> = out
        .stdout
        .split(|b| *b == 0)
        .filter(|s| !s.is_empty())
        .map(|s| root.join(String::from_utf8_lossy(s).as_ref()))
        .filter(|p| p.is_file())
        .collect();
    files.sort();
    files.dedup();
    Some(files)
}

fn walk(root: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    let mut stack = vec![root.to_path_buf()];
    while let Some(d) = stack.pop() {
        let Ok(entries) = std::fs::read_dir(&d) else {
            continue;
        };
        for e in entries.flatten() {
            let p = e.path();
            if p.is_dir() {
                if !p
                    .file_name()
                    .is_some_and(|n| SKIP_DIRS.iter().any(|s| n == *s))
                {
                    stack.push(p);
                }
            } else {
                out.push(p);
            }
        }
    }
    out.sort();
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn real_looking_keys_are_found() {
        let key = format!("let k = \"sk-{}\";", "Ab3dEf6hIj".repeat(3));
        assert_eq!(find_in_text(&key).len(), 1);
        let gh = format!("token=ghp_{}", "a1B2c3D4e5F6".repeat(3));
        assert_eq!(find_in_text(&gh).len(), 1);
        let aws = format!("AKIA{}", "ABCD2345EFGH6789");
        assert_eq!(find_in_text(&aws).len(), 1);
        let pk = format!("-----BEGIN RSA {}-----", "PRIVATE KEY");
        assert_eq!(find_in_text(&pk).len(), 1);
    }

    #[test]
    fn placeholders_and_lookalikes_are_ignored() {
        assert!(find_in_text("sk-your-api-key-goes-here-123456").is_empty());
        assert!(find_in_text("task-0123456789abcdefghijklmn").is_empty());
        assert!(find_in_text("prefix \"sk-\" and r\"sk-[A-Za-z0-9]{20,}\"").is_empty());
    }

    #[test]
    fn forbidden_names() {
        assert!(forbidden_name(".env"));
        assert!(forbidden_name("config/prod.env"));
        assert!(forbidden_name(".env.local"));
        assert!(forbidden_name("certs/server.pem"));
        assert!(!forbidden_name(".env.example"));
        assert!(!forbidden_name("src/env.rs"));
    }
}

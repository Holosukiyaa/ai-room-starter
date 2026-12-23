//! 用 syn 读源码：lib.rs 导出了什么、对外接口指纹、门面规则。

use proc_macro2::{Delimiter, Group, TokenStream, TokenTree};
use quote::ToTokens;
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use syn::{Attribute, Fields, ImplItem, Item, TraitItem, UseTree, Visibility};

pub fn rs_files(dir: &Path) -> Vec<PathBuf> {
    let mut out = Vec::new();
    let mut stack = vec![dir.to_path_buf()];
    while let Some(d) = stack.pop() {
        let Ok(entries) = std::fs::read_dir(&d) else {
            continue;
        };
        for e in entries.flatten() {
            let p = e.path();
            if p.is_dir() {
                stack.push(p);
            } else if p.extension().is_some_and(|x| x == "rs") {
                out.push(p);
            }
        }
    }
    out.sort();
    out
}

fn is_pub(v: &Visibility) -> bool {
    matches!(v, Visibility::Public(_))
}

fn is_cfg_test(attrs: &[Attribute]) -> bool {
    attrs
        .iter()
        .any(|a| a.path().is_ident("cfg") && a.to_token_stream().to_string().contains("test"))
}

/// lib.rs 里 `pub use` 导出的名字。
pub fn exports(lib: &syn::File) -> Vec<String> {
    fn walk(t: &UseTree, out: &mut Vec<String>) {
        match t {
            UseTree::Path(p) => walk(&p.tree, out),
            UseTree::Name(n) => out.push(n.ident.to_string()),
            UseTree::Rename(r) => out.push(r.rename.to_string()),
            UseTree::Glob(_) => out.push("*".into()),
            UseTree::Group(g) => g.items.iter().for_each(|t| walk(t, out)),
        }
    }
    let mut out = Vec::new();
    for item in &lib.items {
        if let Item::Use(u) = item
            && is_pub(&u.vis)
        {
            walk(&u.tree, &mut out);
        }
    }
    out
}

/// 门面规则：lib.rs 只放私有 `mod`、`use`/`pub use`。返回 (阻断, 黄灯)。
pub fn facade_rules(lib: &syn::File) -> (Vec<String>, Vec<String>) {
    let (mut errs, mut warns) = (Vec::new(), Vec::new());
    for item in &lib.items {
        match item {
            Item::Mod(m) => {
                if is_pub(&m.vis) {
                    errs.push(format!(
                        "lib.rs 不允许 `pub mod {}`：改成私有 `mod` + 精确的 `pub use`",
                        m.ident
                    ));
                }
                if m.content.is_some() && !is_cfg_test(&m.attrs) {
                    errs.push(format!("lib.rs 里的内联模块 `{}` 请挪到独立文件", m.ident));
                }
            }
            Item::Use(u) => {
                if is_pub(&u.vis) && u.to_token_stream().to_string().contains('*') {
                    warns.push("lib.rs 里的 `pub use …::*` 会把接口藏起来，建议逐个列出".into());
                }
            }
            Item::ExternCrate(_) => {}
            other => errs.push(format!(
                "lib.rs 只放私有 mod 和 pub use，发现了{}：请挪进私有模块再 pub use 导出",
                kind(other)
            )),
        }
    }
    (errs, warns)
}

fn kind(item: &Item) -> String {
    let named = |what: &str, id: &syn::Ident| format!("{what} `{id}`");
    match item {
        Item::Fn(f) => named("函数", &f.sig.ident),
        Item::Struct(s) => named("结构体", &s.ident),
        Item::Enum(e) => named("枚举", &e.ident),
        Item::Trait(t) => named("trait", &t.ident),
        Item::Type(t) => named("类型别名", &t.ident),
        Item::Const(c) => named("常量", &c.ident),
        Item::Static(s) => named("静态变量", &s.ident),
        Item::Impl(_) => "impl 块".into(),
        Item::Macro(_) => "宏".into(),
        _ => "其他条目".into(),
    }
}

/// 对外接口指纹：只看签名和公开字段，忽略函数体、私有内容和文档注释。
pub fn fingerprint<'a>(files: impl Iterator<Item = &'a syn::File> + Clone) -> String {
    let mut types = BTreeSet::new();
    for f in files.clone() {
        pub_types(&f.items, &mut types);
    }
    let mut out = Vec::new();
    for f in files {
        surface(&f.items, &types, &mut out);
    }
    out.sort();
    fnv(&out.join("\n"))
}

fn pub_types(items: &[Item], set: &mut BTreeSet<String>) {
    for it in items {
        let name = match it {
            Item::Struct(s) if is_pub(&s.vis) => Some(&s.ident),
            Item::Enum(e) if is_pub(&e.vis) => Some(&e.ident),
            Item::Union(u) if is_pub(&u.vis) => Some(&u.ident),
            Item::Type(t) if is_pub(&t.vis) => Some(&t.ident),
            Item::Trait(t) if is_pub(&t.vis) => Some(&t.ident),
            Item::Mod(m) if !is_cfg_test(&m.attrs) => {
                if let Some((_, inner)) = &m.content {
                    pub_types(inner, set);
                }
                None
            }
            _ => None,
        };
        if let Some(n) = name {
            set.insert(n.to_string());
        }
    }
}

fn surface(items: &[Item], types: &BTreeSet<String>, out: &mut Vec<String>) {
    for it in items {
        match it {
            Item::Fn(f) if is_pub(&f.vis) => out.push(format!("fn {}", tokens(&f.sig))),
            Item::Struct(s) if is_pub(&s.vis) => {
                let mut s = s.clone();
                match &mut s.fields {
                    Fields::Named(n) => {
                        n.named = n
                            .named
                            .clone()
                            .into_iter()
                            .filter(|f| is_pub(&f.vis))
                            .collect()
                    }
                    Fields::Unnamed(u) => {
                        u.unnamed = u
                            .unnamed
                            .clone()
                            .into_iter()
                            .filter(|f| is_pub(&f.vis))
                            .collect()
                    }
                    Fields::Unit => {}
                }
                out.push(tokens(&s));
            }
            Item::Enum(e) if is_pub(&e.vis) => out.push(tokens(e)),
            Item::Union(u) if is_pub(&u.vis) => out.push(tokens(u)),
            Item::Type(t) if is_pub(&t.vis) => out.push(tokens(t)),
            Item::Const(c) if is_pub(&c.vis) => {
                out.push(format!("const {}: {}", c.ident, tokens(&c.ty)))
            }
            Item::Static(s) if is_pub(&s.vis) => {
                out.push(format!("static {}: {}", s.ident, tokens(&s.ty)))
            }
            Item::Trait(t) if is_pub(&t.vis) => {
                let mut t = t.clone();
                for ti in &mut t.items {
                    if let TraitItem::Fn(f) = ti {
                        f.default = None;
                        f.semi_token = Some(Default::default());
                    }
                }
                out.push(tokens(&t));
            }
            Item::Use(u) if is_pub(&u.vis) => out.push(tokens(u)),
            Item::Macro(m)
                if m.ident.is_some()
                    && m.attrs.iter().any(|a| a.path().is_ident("macro_export")) =>
            {
                out.push(tokens(m))
            }
            Item::Impl(i) => {
                if !last_ident(&i.self_ty).is_some_and(|t| types.contains(&t)) {
                    continue; // 私有类型的 impl 不算对外接口
                }
                let head = format!("impl{} {}", tokens(&i.generics), tokens(&i.self_ty));
                if let Some((bang, path, _)) = &i.trait_ {
                    let neg = if bang.is_some() { "!" } else { "" };
                    out.push(format!("{head} : {neg}{}", tokens(path)));
                    continue;
                }
                for ii in &i.items {
                    match ii {
                        ImplItem::Fn(f) if is_pub(&f.vis) => {
                            out.push(format!("{head} :: fn {}", tokens(&f.sig)))
                        }
                        ImplItem::Const(c) if is_pub(&c.vis) => {
                            out.push(format!("{head} :: const {}: {}", c.ident, tokens(&c.ty)))
                        }
                        _ => {}
                    }
                }
            }
            Item::Mod(m) if !is_cfg_test(&m.attrs) => {
                if let Some((_, inner)) = &m.content {
                    surface(inner, types, out);
                }
            }
            _ => {}
        }
    }
}

fn last_ident(ty: &syn::Type) -> Option<String> {
    match ty {
        syn::Type::Path(p) => p.path.segments.last().map(|s| s.ident.to_string()),
        syn::Type::Reference(r) => last_ident(&r.elem),
        _ => None,
    }
}

fn tokens<T: ToTokens>(t: &T) -> String {
    strip_docs(t.to_token_stream()).to_string()
}

/// 去掉 `#[doc = ...]`（即 `///` 注释），改注释不算改接口。
fn strip_docs(ts: TokenStream) -> TokenStream {
    let tts: Vec<TokenTree> = ts.into_iter().collect();
    let mut out = Vec::with_capacity(tts.len());
    let mut i = 0;
    while i < tts.len() {
        if let TokenTree::Punct(p) = &tts[i]
            && p.as_char() == '#'
        {
            let mut j = i + 1;
            if let Some(TokenTree::Punct(b)) = tts.get(j)
                && b.as_char() == '!'
            {
                j += 1;
            }
            if let Some(TokenTree::Group(g)) = tts.get(j)
                && g.delimiter() == Delimiter::Bracket
                && matches!(g.stream().into_iter().next(), Some(TokenTree::Ident(id)) if id == "doc")
            {
                i = j + 1;
                continue;
            }
        }
        out.push(match &tts[i] {
            TokenTree::Group(g) => {
                let mut ng = Group::new(g.delimiter(), strip_docs(g.stream()));
                ng.set_span(g.span());
                TokenTree::Group(ng)
            }
            t => t.clone(),
        });
        i += 1;
    }
    out.into_iter().collect()
}

/// 稳定的 64 位 FNV-1a（跨 Rust 版本不变，适合写进 lock 文件）。
pub fn fnv(s: &str) -> String {
    let mut h: u64 = 0xcbf2_9ce4_8422_2325;
    for b in s.bytes() {
        h ^= u64::from(b);
        h = h.wrapping_mul(0x0100_0000_01b3);
    }
    format!("{h:016x}")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fp(src: &str) -> String {
        let f = syn::parse_file(src).unwrap();
        fingerprint(std::iter::once(&f))
    }

    #[test]
    fn body_and_docs_do_not_count() {
        let a = fp("/// 旧注释\npub fn f(x: u8) -> u8 { x }\nfn private() {}");
        let b =
            fp("/// 新注释\n/// 多一行\npub fn f(x: u8) -> u8 { x + 1 }\nfn private2(y: i32) {}");
        assert_eq!(a, b);
    }

    #[test]
    fn signature_counts() {
        assert_ne!(fp("pub fn f(x: u8) {}"), fp("pub fn f(x: u16) {}"));
    }

    #[test]
    fn private_fields_do_not_count() {
        assert_eq!(
            fp("pub struct S { pub a: u8, b: u8 }"),
            fp("pub struct S { pub a: u8, c: String }")
        );
        assert_ne!(
            fp("pub struct S { pub a: u8 }"),
            fp("pub struct S { pub a: u16 }")
        );
    }

    #[test]
    fn pub_methods_count_private_do_not() {
        let base = fp("pub struct S;\nimpl S { pub fn a(&self) {} fn b(&self) {} }");
        assert_eq!(
            base,
            fp("pub struct S;\nimpl S { pub fn a(&self) {} fn c(&self, x: u8) {} }")
        );
        assert_ne!(
            base,
            fp("pub struct S;\nimpl S { pub fn a(&self, x: u8) {} }")
        );
    }

    #[test]
    fn facade_rejects_pub_mod_and_items() {
        let f = syn::parse_file("pub mod a;\nmod b;\npub use b::X;\npub fn bad() {}").unwrap();
        let (errs, _) = facade_rules(&f);
        assert_eq!(errs.len(), 2, "{errs:?}");
        assert_eq!(exports(&f), vec!["X".to_string()]);
    }
}

//! 用 syn 读源码：导出、门面规则、越界引用扫描、对外接口指纹。

use proc_macro2::{Delimiter, Group, TokenStream, TokenTree};
use quote::ToTokens;
use std::collections::{BTreeMap, BTreeSet};
use std::path::{Component, Path, PathBuf};
use syn::spanned::Spanned;
use syn::{Attribute, Fields, ImplItem, Item, ItemImpl, TraitItem, UseTree, Visibility};

/// 房间目录下所有 .rs 文件（跳过 target/）。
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
                if p.file_name().is_some_and(|n| n != "target") {
                    stack.push(p);
                }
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

// ───────────────────────── 测试代码识别 ─────────────────────────

fn item_attrs(item: &Item) -> &[Attribute] {
    match item {
        Item::Fn(i) => &i.attrs,
        Item::Mod(i) => &i.attrs,
        Item::Impl(i) => &i.attrs,
        Item::Struct(i) => &i.attrs,
        Item::Enum(i) => &i.attrs,
        Item::Const(i) => &i.attrs,
        Item::Static(i) => &i.attrs,
        Item::Use(i) => &i.attrs,
        Item::Trait(i) => &i.attrs,
        Item::Type(i) => &i.attrs,
        Item::Macro(i) => &i.attrs,
        _ => &[],
    }
}

fn is_test_item(item: &Item) -> bool {
    let attrs = item_attrs(item);
    is_cfg_test(attrs) || attrs.iter().any(|a| a.path().is_ident("test"))
}

/// 源码文件里内联测试（`#[cfg(test)]` 条目、`#[test]` 函数）占的非空行数。
pub fn inline_test_lines(text: &str, file: &syn::File) -> usize {
    fn walk(items: &[Item], out: &mut Vec<(usize, usize)>) {
        for it in items {
            if is_test_item(it) {
                let sp = it.span();
                out.push((sp.start().line, sp.end().line));
            } else if let Item::Mod(m) = it
                && let Some((_, inner)) = &m.content
            {
                walk(inner, out);
            }
        }
    }
    let mut ranges = Vec::new();
    walk(&file.items, &mut ranges);
    let lines: Vec<&str> = text.lines().collect();
    let mut counted = vec![false; lines.len()];
    for (start, end) in ranges {
        for slot in counted
            .iter_mut()
            .take(end.min(lines.len()))
            .skip(start.saturating_sub(1))
        {
            *slot = true;
        }
    }
    lines
        .iter()
        .zip(counted)
        .filter(|(l, c)| *c && !l.trim().is_empty())
        .count()
}

/// `#[cfg(test)] mod x;` 指向的文件和目录：里面的代码整份算测试。
pub fn test_mod_paths(path: &Path, file: &syn::File) -> Vec<PathBuf> {
    let parent = path.parent().unwrap_or(Path::new(""));
    let stem = path.file_stem().and_then(|s| s.to_str()).unwrap_or("");
    let dir = if matches!(stem, "lib" | "main" | "mod") {
        parent.to_path_buf()
    } else {
        parent.join(stem)
    };
    let mut out = Vec::new();
    for it in &file.items {
        if let Item::Mod(m) = it
            && m.content.is_none()
            && is_cfg_test(&m.attrs)
        {
            let name = m.ident.to_string();
            out.push(dir.join(format!("{name}.rs")));
            out.push(dir.join(name));
        }
    }
    out
}

fn is_cfg_test(attrs: &[Attribute]) -> bool {
    attrs
        .iter()
        .any(|a| a.path().is_ident("cfg") && a.to_token_stream().to_string().contains("test"))
}

fn has_macro_export(attrs: &[Attribute]) -> bool {
    attrs.iter().any(|a| a.path().is_ident("macro_export"))
}

// ───────────────────────── 门面 ─────────────────────────

/// lib.rs 里 `pub use` 导出的名字（重命名后的名字）。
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

/// `pub use` 指向的原始名字；遇到 `*` 时 glob = true。
fn use_sources(t: &UseTree, out: &mut Vec<String>, glob: &mut bool) {
    match t {
        UseTree::Path(p) => use_sources(&p.tree, out, glob),
        UseTree::Name(n) => out.push(n.ident.to_string()),
        UseTree::Rename(r) => out.push(r.ident.to_string()),
        UseTree::Glob(_) => *glob = true,
        UseTree::Group(g) => g.items.iter().for_each(|t| use_sources(t, out, glob)),
    }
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

// ───────────────────────── 越界引用扫描 ─────────────────────────

/// 越界引用扫描。按 token 扫，所以注释、字符串不会误报，藏在其他宏参数里的也能找到：
/// - `#[path = …]`、`#[cfg_attr(…, path = …)]` 一律拦；
/// - `include!` / `include_str!` / `include_bytes!` 只能用字面量路径，且不能指出本房间目录
///   （例外：`concat!(env!("OUT_DIR"), …)`，即 build.rs 生成的代码）。
pub fn boundary_violations(text: &str, file: &Path, room_dir: &Path) -> Vec<String> {
    let Ok(ts) = text.parse::<TokenStream>() else {
        return Vec::new(); // 语法错误由解析环节报告
    };
    let mut out = Vec::new();
    scan_tokens(ts, file, &normalize(room_dir), &mut out);
    out
}

fn scan_tokens(ts: TokenStream, file: &Path, room: &Path, out: &mut Vec<String>) {
    let tts: Vec<TokenTree> = ts.into_iter().collect();
    for (i, tt) in tts.iter().enumerate() {
        match tt {
            TokenTree::Punct(p) if p.as_char() == '#' => {
                let mut j = i + 1;
                if matches!(tts.get(j), Some(TokenTree::Punct(b)) if b.as_char() == '!') {
                    j += 1;
                }
                if let Some(TokenTree::Group(g)) = tts.get(j)
                    && g.delimiter() == Delimiter::Bracket
                {
                    let inner: Vec<TokenTree> = g.stream().into_iter().collect();
                    let line = p.span().start().line;
                    match inner.first() {
                        Some(TokenTree::Ident(id)) if id == "path" => out.push(format!(
                            "第 {line} 行用了 #[path]：房间之间只能通过 Cargo 依赖互相使用"
                        )),
                        Some(TokenTree::Ident(id)) if id == "cfg_attr" && cfg_attr_has_path(&inner) => {
                            out.push(format!(
                                "第 {line} 行用了 #[cfg_attr(…, path = …)]：房间之间只能通过 Cargo 依赖互相使用"
                            ))
                        }
                        _ => {}
                    }
                }
            }
            TokenTree::Ident(id)
                if (id == "include" || id == "include_str" || id == "include_bytes")
                    && matches!(tts.get(i + 1), Some(TokenTree::Punct(b)) if b.as_char() == '!')
                    && let Some(TokenTree::Group(g)) = tts.get(i + 2) =>
            {
                let line = id.span().start().line;
                match syn::parse2::<syn::LitStr>(g.stream()) {
                    Ok(lit) => {
                        let base = file.parent().unwrap_or(Path::new(""));
                        if !normalize(&base.join(lit.value())).starts_with(room) {
                            out.push(format!(
                                "第 {line} 行 {id}!(\"{}\") 指向本房间以外：房间之间只能通过 Cargo 依赖互相使用",
                                lit.value()
                            ));
                        }
                    }
                    Err(_) if g.stream().to_string().contains("\"OUT_DIR\"") => {}
                    Err(_) => out.push(format!(
                        "第 {line} 行 {id}! 只能写字面量路径（build.rs 生成的代码可用 concat!(env!(\"OUT_DIR\"), …)）"
                    )),
                }
            }
            _ => {}
        }
        if let TokenTree::Group(g) = tt {
            scan_tokens(g.stream(), file, room, out);
        }
    }
}

fn cfg_attr_has_path(inner: &[TokenTree]) -> bool {
    let Some(TokenTree::Group(args)) = inner.get(1) else {
        return false;
    };
    let toks: Vec<TokenTree> = args.stream().into_iter().collect();
    toks.windows(2).any(|w| {
        matches!(&w[0], TokenTree::Ident(id) if id == "path")
            && matches!(&w[1], TokenTree::Punct(p) if p.as_char() == '=')
    })
}

/// 纯字面量的路径归一化（处理 `..` 和 `.`，不访问文件系统）。
pub fn normalize(p: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for c in p.components() {
        match c {
            Component::ParentDir => {
                out.pop();
            }
            Component::CurDir => {}
            other => out.push(other.as_os_str()),
        }
    }
    out
}

// ───────────────────────── 对外接口指纹 ─────────────────────────

/// 对外接口指纹。从 lib.rs 的 `pub use` 出发，只算真正导出的条目，
/// 再顺着签名把用到的公开类型、相关 impl（含「本房 trait for 外部类型」）带进来；
/// `interface` 是 metadata 里声明的接口文件（比如命令行参数定义），整份 token 计入。
/// 函数体、私有内容、文档注释都不算。
pub fn fingerprint(lib: Option<&syn::File>, files: &[&syn::File], interface: &[String]) -> String {
    let mut out: Vec<String> = interface.iter().map(|s| format!("interface {s}")).collect();
    let mut queue: Vec<String> = Vec::new();
    let mut glob = false;
    if let Some(lib) = lib {
        for item in &lib.items {
            if let Item::Use(u) = item
                && is_pub(&u.vis)
            {
                out.push(tokens(u));
                use_sources(&u.tree, &mut queue, &mut glob);
            }
        }
    }

    let mut named: BTreeMap<String, Vec<&Item>> = BTreeMap::new();
    let mut impls: Vec<&ItemImpl> = Vec::new();
    for f in files {
        index(&f.items, &mut named, &mut impls);
    }
    for (name, items) in &named {
        let exported_macro = items
            .iter()
            .any(|i| matches!(i, Item::Macro(m) if has_macro_export(&m.attrs)));
        if exported_macro || (glob && items.iter().any(|i| render(i).is_some())) {
            queue.push(name.clone());
        }
    }

    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut impl_done = vec![false; impls.len()];
    loop {
        while let Some(name) = queue.pop() {
            if !seen.insert(name.clone()) {
                continue;
            }
            for item in named.get(&name).into_iter().flatten() {
                if let Some((text, refs)) = render(item) {
                    out.push(text);
                    queue.extend(refs);
                }
            }
        }
        let mut progressed = false;
        for (k, imp) in impls.iter().enumerate() {
            if impl_done[k] {
                continue;
            }
            let ty = last_ident(&imp.self_ty);
            let tr = imp
                .trait_
                .as_ref()
                .and_then(|(_, p, _)| p.segments.last().map(|s| s.ident.to_string()));
            let hit = |n: &Option<String>| n.as_ref().is_some_and(|n| seen.contains(n));
            if !(hit(&ty) || hit(&tr)) {
                continue;
            }
            impl_done[k] = true;
            progressed = true;
            for (text, refs) in render_impl(imp) {
                out.push(text);
                queue.extend(refs);
            }
        }
        if !progressed && queue.is_empty() {
            break;
        }
    }
    out.sort();
    fnv(&out.join("\n"))
}

/// 整份文件的 token（去掉文档注释），用于 interface 文件。
pub fn file_tokens(file: &syn::File) -> String {
    tokens(file)
}

fn index<'a>(
    items: &'a [Item],
    named: &mut BTreeMap<String, Vec<&'a Item>>,
    impls: &mut Vec<&'a ItemImpl>,
) {
    for it in items {
        let name = match it {
            Item::Fn(f) => Some(f.sig.ident.to_string()),
            Item::Struct(s) => Some(s.ident.to_string()),
            Item::Enum(e) => Some(e.ident.to_string()),
            Item::Union(u) => Some(u.ident.to_string()),
            Item::Type(t) => Some(t.ident.to_string()),
            Item::Const(c) => Some(c.ident.to_string()),
            Item::Static(s) => Some(s.ident.to_string()),
            Item::Trait(t) => Some(t.ident.to_string()),
            Item::Macro(m) => m.ident.as_ref().map(|i| i.to_string()),
            Item::Impl(i) => {
                impls.push(i);
                None
            }
            Item::Mod(m) if !is_cfg_test(&m.attrs) => {
                if let Some((_, inner)) = &m.content {
                    index(inner, named, impls);
                }
                None
            }
            _ => None,
        };
        if let Some(n) = name {
            named.entry(n).or_default().push(it);
        }
    }
}

/// 公开条目的签名文本 + 签名里出现的标识符（用来继续追踪类型）。非公开返回 None。
fn render(item: &Item) -> Option<(String, Vec<String>)> {
    let ts = match item {
        Item::Fn(f) if is_pub(&f.vis) => f.sig.to_token_stream(),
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
            s.to_token_stream()
        }
        Item::Enum(e) if is_pub(&e.vis) => e.to_token_stream(),
        Item::Union(u) if is_pub(&u.vis) => u.to_token_stream(),
        Item::Type(t) if is_pub(&t.vis) => t.to_token_stream(),
        Item::Const(c) if is_pub(&c.vis) => {
            let (id, ty) = (&c.ident, &c.ty);
            quote::quote!(const #id: #ty)
        }
        Item::Static(s) if is_pub(&s.vis) => {
            let (id, ty) = (&s.ident, &s.ty);
            quote::quote!(static #id: #ty)
        }
        Item::Trait(t) if is_pub(&t.vis) => {
            let mut t = t.clone();
            for ti in &mut t.items {
                if let TraitItem::Fn(f) = ti {
                    f.default = None;
                    f.semi_token = Some(Default::default());
                }
            }
            t.to_token_stream()
        }
        Item::Macro(m) if has_macro_export(&m.attrs) => m.to_token_stream(),
        _ => return None,
    };
    let ts = strip_docs(ts);
    let mut refs = Vec::new();
    idents(&ts, &mut refs);
    Some((ts.to_string(), refs))
}

fn render_impl(imp: &ItemImpl) -> Vec<(String, Vec<String>)> {
    let (generics, self_ty) = (&imp.generics, &imp.self_ty);
    let head = quote::quote!(impl #generics #self_ty);
    let mut out = Vec::new();
    let mut push = |ts: TokenStream| {
        let ts = strip_docs(ts);
        let mut refs = Vec::new();
        idents(&ts, &mut refs);
        out.push((ts.to_string(), refs));
    };
    if let Some((bang, path, _)) = &imp.trait_ {
        push(quote::quote!(#head : #bang #path));
        return out;
    }
    for ii in &imp.items {
        match ii {
            ImplItem::Fn(f) if is_pub(&f.vis) => {
                let sig = &f.sig;
                push(quote::quote!(#head :: #sig));
            }
            ImplItem::Const(c) if is_pub(&c.vis) => {
                let (id, ty) = (&c.ident, &c.ty);
                push(quote::quote!(#head :: const #id: #ty));
            }
            _ => {}
        }
    }
    out
}

fn idents(ts: &TokenStream, out: &mut Vec<String>) {
    for tt in ts.clone() {
        match tt {
            TokenTree::Ident(i) => out.push(i.to_string()),
            TokenTree::Group(g) => idents(&g.stream(), out),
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

    /// lib：门面源码；imp：实现源码。
    fn fp(lib: &str, imp: &str) -> String {
        let lib = syn::parse_file(lib).unwrap();
        let imp = syn::parse_file(imp).unwrap();
        fingerprint(Some(&lib), &[&lib, &imp], &[])
    }

    const LIB: &str = "mod imp;\npub use imp::{f, S, Tr};";

    #[test]
    fn body_and_docs_do_not_count() {
        let a = fp(LIB, "/// 旧\npub fn f(x: u8) -> u8 { x }\nfn private() {}");
        let b = fp(
            LIB,
            "/// 新\n/// 多一行\npub fn f(x: u8) -> u8 { x + 1 }\nfn other(y: i32) {}",
        );
        assert_eq!(a, b);
    }

    #[test]
    fn exported_signature_counts() {
        assert_ne!(
            fp(LIB, "pub fn f(x: u8) {}"),
            fp(LIB, "pub fn f(x: u16) {}")
        );
    }

    #[test]
    fn unexported_pub_items_do_not_count() {
        assert_eq!(
            fp(LIB, "pub fn f() {}\npub fn helper(a: u8) {}"),
            fp(LIB, "pub fn f() {}\npub fn helper(a: String, b: bool) {}")
        );
    }

    #[test]
    fn types_reachable_from_signatures_count() {
        // Hidden 没导出，但 f 的返回值用到了它：它的公开字段变了也算接口变化
        assert_ne!(
            fp(
                LIB,
                "pub fn f() -> Hidden { todo!() }\npub struct Hidden { pub a: u8 }"
            ),
            fp(
                LIB,
                "pub fn f() -> Hidden { todo!() }\npub struct Hidden { pub a: u16 }"
            )
        );
    }

    #[test]
    fn private_fields_do_not_count() {
        assert_eq!(
            fp(LIB, "pub struct S { pub a: u8, b: u8 }"),
            fp(LIB, "pub struct S { pub a: u8, c: String }")
        );
    }

    #[test]
    fn methods_of_exported_types_count() {
        let base = fp(
            LIB,
            "pub struct S;\nimpl S { pub fn a(&self) {} fn b(&self) {} }",
        );
        assert_eq!(
            base,
            fp(
                LIB,
                "pub struct S;\nimpl S { pub fn a(&self) {} fn c(&self, x: u8) {} }"
            )
        );
        assert_ne!(
            base,
            fp(LIB, "pub struct S;\nimpl S { pub fn a(&self, x: u8) {} }")
        );
    }

    #[test]
    fn local_trait_for_external_type_counts() {
        let base = "pub trait Tr { fn go(&self); }";
        assert_ne!(
            fp(LIB, base),
            fp(
                LIB,
                &format!("{base}\nimpl Tr for String {{ fn go(&self) {{}} }}")
            )
        );
    }

    #[test]
    fn interface_files_count() {
        let lib = syn::parse_file("fn main() {}").unwrap();
        let a = fingerprint(None, &[&lib], &["fn parse ( ) { \"--discount\" }".into()]);
        let b = fingerprint(None, &[&lib], &["fn parse ( ) { \"--rate\" }".into()]);
        assert_ne!(a, b);
    }

    #[test]
    fn facade_rejects_pub_mod_and_items() {
        let f = syn::parse_file("pub mod a;\nmod b;\npub use b::X;\npub fn bad() {}").unwrap();
        let (errs, _) = facade_rules(&f);
        assert_eq!(errs.len(), 2, "{errs:?}");
        assert_eq!(exports(&f), vec!["X".to_string()]);
    }

    fn scan(src: &str) -> Vec<String> {
        let room = Path::new("/w/app/cli");
        boundary_violations(src, &room.join("src/main.rs"), room)
    }

    #[test]
    fn path_attr_any_spacing_is_caught() {
        assert_eq!(scan("#[ path = \"../x.rs\" ] mod x;").len(), 1);
        assert_eq!(scan("#[path=\"x.rs\"] mod x;").len(), 1);
        assert_eq!(scan("#[cfg_attr(test, path = \"x.rs\")] mod x;").len(), 1);
    }

    #[test]
    fn comments_and_strings_do_not_trigger() {
        assert!(
            scan("/// 禁止使用 #[path]\n// include!(\"../../x\")\nfn f() { let _ = \"#[path]\"; }")
                .is_empty()
        );
    }

    #[test]
    fn include_outside_room_is_caught_even_inside_other_macros() {
        assert_eq!(
            scan("include!(\"../../../core/pricing/src/calc.rs\");").len(),
            1
        );
        assert_eq!(
            scan("fn f() { println!(\"{}\", include_str!(\"../../../x.md\")); }").len(),
            1
        );
        assert_eq!(
            scan("const B: &[u8] = include_bytes!(concat!(\"a\", \"b\"));").len(),
            1
        );
    }

    #[test]
    fn include_inside_room_is_fine() {
        assert!(scan("const S: &str = include_str!(\"banner.txt\");").is_empty());
        assert!(scan("const S: &str = include_str!(\"../ROOM.md\");").is_empty());
        assert!(scan("include!(concat!(env!(\"OUT_DIR\"), \"/gen.rs\"));").is_empty());
    }
}

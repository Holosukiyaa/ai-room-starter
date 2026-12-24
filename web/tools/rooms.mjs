#!/usr/bin/env node
// 房间式施工工具（前端版）。用法：node tools/rooms.mjs <命令>，不带参数看帮助。
// 只依赖 @babel/parser（解析 TS / JSX），其余都是 Node 标准库。

import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import { builtinModules, createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PLACEHOLDER = "待填写"; // 出现在 ROOM.md 或 room.json 里就说明模板还没写完
const LOCK_FILE = "rooms.lock";
const MAP_FILE = "MAP.md";
const ID_RE = /^[A-Z][A-Za-z0-9]{0,7}$/;
const NAME_RE = /^[a-z][a-z0-9-]*$/;
const CODE_EXT = [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"];
const RESOLVE_EXT = [".ts", ".tsx", ".js", ".jsx", ".mjs", ".css", ".json"];
const TEST_RE = /\.(test|spec)\.[cm]?[jt]sx?$/;
const SKIP_DIRS = new Set([".git", "node_modules", "dist", "build", "coverage", ".vite"]);
const HEX = "#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})";
const COLOR_LITERAL = new RegExp(`^\\s*(${HEX}|(rgba?|hsla?|oklch|oklab|hwb)\\(.*\\))\\s*$`);
const CSS_COLOR = new RegExp(`${HEX}(?![0-9a-fA-F])|\\b(?:rgba?|hsla?|oklch|oklab|hwb)\\(`, "g");
const ROOT_CONFIGS = new Set([
  "package.json",
  "pnpm-lock.yaml",
  "tsconfig.json",
  "vite.config.ts",
  "rooms.config.json",
]);
const BIN = {
  vitest: "node_modules/vitest/vitest.mjs",
  tsc: "node_modules/typescript/bin/tsc",
  biome: "node_modules/@biomejs/biome/bin/biome",
  vite: "node_modules/vite/bin/vite.js",
};

const HELP = `
房间式施工工具 · node tools/rooms.mjs <命令>

  init <项目名> [--clean]                          给项目改名（--clean 删掉示例业务房间）
  new <层>/<名字> --id X --title 中文名             新建一间房（组件 + 样式 + 测试 + 说明）
  map                                              刷新 MAP.md
  check                                            体检（只读，CI 用）
  lock [--force]                                   登记接口指纹（改完 ROOM.md 后运行）
  gate                                             提交前门禁：检查暂存区快照（+ biome）
  test [--all] [--base <分支>] [--dry-run]          只测改动的房间和依赖它们的房间
  hooks                                            安装 git pre-commit 钩子
  ci                                               biome + tsc + 体检 + 全量测试 + 构建
`;

class Fail extends Error {}

// ───────────────────────── 小工具 ─────────────────────────

const rel = (p) => path.relative(ROOT, p).split(path.sep).join("/");
const sha = (s) => createHash("sha256").update(s).digest("hex").slice(0, 16);
const nonBlank = (t) => t.split(/\r?\n/).filter((l) => l.trim()).length;
const read = (p) => fs.readFileSync(p, "utf8").replace(/^\uFEFF/, "");
const readJson = (p) => JSON.parse(read(p));
const writeText = (p, t) => fs.writeFileSync(p, t.replace(/\r\n/g, "\n"), "utf8");
const isFile = (p) => fs.existsSync(p) && fs.statSync(p).isFile();
const isDir = (p) => fs.existsSync(p) && fs.statSync(p).isDirectory();

function walk(dir, out = []) {
  if (!isDir(dir)) return out;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (SKIP_DIRS.has(e.name)) continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else out.push(p);
  }
  return out.sort((a, b) => rel(a).localeCompare(rel(b)));
}

let babel;
function parseCode(file, text) {
  if (!babel) {
    try {
      babel = createRequire(path.join(ROOT, "package.json"))("@babel/parser");
    } catch {
      throw new Fail("找不到 @babel/parser：先运行 pnpm install");
    }
  }
  const plugins = file.endsWith(".ts") ? ["typescript"] : ["typescript", "jsx"];
  return babel.parse(text, { sourceType: "module", plugins });
}

/** 遍历 AST，fn(node, parent)。 */
function visit(node, fn, parent = null) {
  if (!node || typeof node.type !== "string") return;
  fn(node, parent);
  for (const key of Object.keys(node)) {
    if (key === "loc" || key.endsWith("Comments") || key === "extra") continue;
    const v = node[key];
    if (Array.isArray(v)) for (const c of v) visit(c, fn, node);
    else if (v && typeof v.type === "string") visit(v, fn, node);
  }
}

const nameOf = (n) => n?.name ?? n?.value;

// ───────────────────────── 配置与房间发现 ─────────────────────────

function load(root = ROOT) {
  const p = path.join(root, "rooms.config.json");
  if (!isFile(p)) throw new Fail("缺少 rooms.config.json");
  const c = readJson(p);
  const cfg = {
    project: c.project ?? "project",
    src: c.src ?? "src",
    layers: c.layers ?? [],
    isolated: new Set(c.isolated_layers ?? []),
    labels: c.layer_labels ?? {},
    tokens: c.tokens,
    maxDocChars: c.max_doc_chars ?? 600,
    maxDocBytes: c.max_doc_bytes ?? 2048,
    maxRoomLines: c.max_room_lines ?? 1200,
    maxComponentLines: c.max_component_lines ?? 300,
    maxTestRatio: c.max_test_ratio ?? 1.0,
    minTestBudget: c.min_test_budget ?? 80,
    dependencies: c.dependencies ?? {},
  };
  if (!cfg.layers.length) throw new Fail("rooms.config.json 缺少 layers");
  const rooms = [];
  for (const layer of cfg.layers) {
    const ldir = path.join(root, cfg.src, layer);
    if (!isDir(ldir)) continue;
    for (const e of fs.readdirSync(ldir, { withFileTypes: true })) {
      const dir = path.join(ldir, e.name);
      if (!e.isDirectory() || !isFile(path.join(dir, "room.json"))) continue;
      let meta = {};
      let metaError = "";
      try {
        meta = readJson(path.join(dir, "room.json"));
      } catch (err) {
        metaError = `room.json 解析失败：${err.message}`;
      }
      const str = (k) => (typeof meta[k] === "string" ? meta[k].trim() : "");
      const id = str("id");
      const title = str("title") || e.name;
      rooms.push({
        name: e.name,
        layer,
        dir,
        rel: rel(dir),
        meta,
        metaError,
        field: str,
        id,
        title,
        tag: `[${id || "?"} ${title}]`,
        depends: Array.isArray(meta.depends) ? meta.depends.map(String) : [],
      });
    }
  }
  const li = (l) => cfg.layers.indexOf(l);
  rooms.sort((a, b) => li(a.layer) - li(b.layer) || a.id.localeCompare(b.id) || a.name.localeCompare(b.name));
  return {
    cfg,
    rooms,
    byName: (n) => rooms.find((r) => r.name === n),
    owner: (p) => rooms.find((r) => p === r.dir || p.startsWith(r.dir + path.sep)),
    layerIndex: li,
  };
}

/** tsconfig.json 允许注释和尾逗号：按字符扫描去掉，字符串里的内容不动。 */
function stripJsonc(s) {
  let out = "";
  let inStr = false;
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    const n = s[i + 1];
    if (inStr) {
      out += c;
      if (c === "\\") out += s[++i] ?? "";
      else if (c === '"') inStr = false;
    } else if (c === '"') {
      inStr = true;
      out += c;
    } else if (c === "/" && n === "/") {
      while (i < s.length && s[i] !== "\n") i++;
      out += "\n";
    } else if (c === "/" && n === "*") {
      i += 2;
      while (i < s.length && !(s[i] === "*" && s[i + 1] === "/")) i++;
      i++;
    } else out += c;
  }
  return out.replace(/,(\s*[}\]])/g, "$1");
}

function loadAliases() {
  const p = path.join(ROOT, "tsconfig.json");
  if (!isFile(p)) return [];
  let cfg;
  try {
    cfg = JSON.parse(stripJsonc(read(p)));
  } catch {
    return [];
  }
  const base = path.resolve(ROOT, cfg.compilerOptions?.baseUrl ?? ".");
  return Object.entries(cfg.compilerOptions?.paths ?? {}).map(([pattern, targets]) => ({
    pattern,
    target: path.resolve(base, targets[0]),
  }));
}

/** 把 import 的路径解析成：文件 / npm 包 / Node 内置模块。 */
function resolveSpec(spec, fromFile, aliases) {
  const clean = spec.split("?")[0];
  let base = null;
  if (clean.startsWith(".") || clean.startsWith("/")) {
    base = path.resolve(path.dirname(fromFile), clean);
  } else {
    for (const { pattern, target } of aliases) {
      const star = pattern.indexOf("*");
      if (star < 0) {
        if (clean === pattern) base = target;
      } else {
        const pre = pattern.slice(0, star);
        const post = pattern.slice(star + 1);
        if (clean.startsWith(pre) && clean.endsWith(post) && clean.length >= pre.length + post.length) {
          base = path.normalize(target.replace("*", clean.slice(pre.length, clean.length - post.length)));
        }
      }
      if (base) break;
    }
  }
  if (base === null) {
    if (clean.startsWith("node:") || builtinModules.includes(clean.split("/")[0])) return { kind: "builtin" };
    if (clean.startsWith("virtual:")) return { kind: "virtual" };
    const parts = clean.split("/");
    return { kind: "package", name: clean.startsWith("@") ? parts.slice(0, 2).join("/") : parts[0] };
  }
  const candidates = [
    base,
    ...RESOLVE_EXT.map((e) => base + e),
    ...RESOLVE_EXT.map((e) => path.join(base, `index${e}`)),
  ];
  const hit = candidates.find(isFile);
  return { kind: "file", path: hit ?? base };
}

// ───────────────────────── 读源码 ─────────────────────────

function facadeFile(room) {
  return ["index.ts", "index.tsx", "index.js", "index.jsx"].map((f) => path.join(room.dir, f)).find(isFile);
}

function kindOf(st) {
  const map = {
    ImportDeclaration: "import 语句",
    FunctionDeclaration: "函数",
    VariableDeclaration: "变量",
    ClassDeclaration: "类",
    ExportDefaultDeclaration: "默认导出",
    TSInterfaceDeclaration: "接口",
    TSTypeAliasDeclaration: "类型",
  };
  if (st.type === "ExportNamedDeclaration") return st.declaration ? "带实现的导出" : "导出本地名字";
  return map[st.type] ?? "其他语句";
}

/** 读门面 index.ts：拿到导出名单，并检查门面纯度。 */
function readFacade(room, f) {
  const file = facadeFile(room);
  if (!file) {
    f.errors.push("缺少 index.ts（房间的大门）");
    return null;
  }
  let ast;
  try {
    ast = parseCode(file, read(file));
  } catch (e) {
    f.errors.push(`${rel(file)} 解析失败：${e.message}`);
    return null;
  }
  const exports = [];
  const origins = new Map();
  for (const st of ast.program.body) {
    if (st.type === "ExportNamedDeclaration" && st.source && !st.declaration) {
      const src = st.source.value;
      const target = resolveSpec(src, file, []);
      if (!src.startsWith("./") || !target.path.startsWith(room.dir + path.sep)) {
        f.errors.push(`index.ts 只能导出本房间的文件，发现了 from "${src}"`);
        continue;
      }
      for (const sp of st.specifiers) {
        if (sp.type !== "ExportSpecifier") {
          f.errors.push("index.ts 不允许 export * as：逐个列出导出的名字");
          continue;
        }
        const exported = nameOf(sp.exported);
        exports.push(exported);
        origins.set(exported, { file: target.path, name: nameOf(sp.local) });
      }
    } else if (st.type === "ExportAllDeclaration") {
      f.errors.push("index.ts 不允许 export *：逐个列出导出的名字，读大门的人才知道接口有哪些");
    } else {
      f.errors.push(
        `index.ts 只放 export { … } from "./…"，第 ${st.loc.start.line} 行发现了${kindOf(st)}：请挪进房间里的文件再从这里导出`,
      );
    }
  }
  return { file, exports, origins };
}

function loadTokens(ws) {
  if (!ws.cfg.tokens) return null;
  const p = path.join(ROOT, ws.cfg.tokens);
  if (!isFile(p)) return null;
  return new Set([...read(p).matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));
}

function checkCss(file, text, room, f, tokens) {
  const where = rel(file);
  if (!file.endsWith(".module.css")) {
    f.errors.push(`${where} 房间里只用 CSS Modules（*.module.css）：普通 .css 是全局样式，会影响别的房间`);
  }
  const css = text.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " "));
  const lineOf = (i) => css.slice(0, i).split("\n").length;
  for (const m of css.matchAll(CSS_COLOR)) {
    f.errors.push(`${where}:${lineOf(m.index)} 裸颜色值 ${m[0]}：颜色只能用设计变量 var(--color-…)`);
  }
  for (const m of css.matchAll(/\b(?:repeating-)?(?:linear|radial|conic)-gradient\(/g)) {
    f.errors.push(
      `${where}:${lineOf(m.index)} 不要在组件样式里写渐变 ${m[0]}…：保持扁平克制，确需渐变请收进 tokens.css 变量`,
    );
  }
  for (const m of css.matchAll(/\bbox-shadow\s*:\s*([^;}]+)/g)) {
    const v = m[1].trim();
    if (!/^(?:none|inherit|initial|unset|var\(\s*--[\w-]+\s*\))$/.test(v)) {
      f.errors.push(`${where}:${lineOf(m.index)} 裸 box-shadow：阴影只能用 var(--shadow-…) 或 none`);
    }
  }
  for (const m of css.matchAll(/\bz-index\s*:\s*([^;}]+)/g)) {
    const v = m[1].trim();
    if (!/^(?:auto|0|1|-1|inherit|initial|unset|var\(\s*--[\w-]+\s*\))$/.test(v)) {
      f.errors.push(
        `${where}:${lineOf(m.index)} 魔法 z-index: ${v}：层级只能用 var(--z-…)（在 tokens.css 统一维护）或 auto / 0 / 1 / -1`,
      );
    }
  }
  for (const m of css.matchAll(/\b100vw\b/g)) {
    f.errors.push(`${where}:${lineOf(m.index)} 不要写 100vw（带竖滚动条时必出横滚）：改用 100%`);
  }
  if (!css.includes(":focus-visible")) {
    for (const m of css.matchAll(/\boutline\s*:\s*(?:none|0)\b/g)) {
      f.errors.push(
        `${where}:${lineOf(m.index)} 不要直接去掉 outline（键盘焦点会消失）：保留默认轮廓，或配好 :focus-visible 替代样式`,
      );
    }
  }
  for (const m of css.matchAll(/!important/g)) {
    f.errors.push(`${where}:${lineOf(m.index)} 不要用 !important：改选择器或拆组件`);
  }
  for (const m of css.matchAll(/:global\b/g)) {
    f.errors.push(`${where}:${lineOf(m.index)} 不要写 :global：全局样式只放在 src/styles/`);
  }
  const local = new Set([...css.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));
  if (tokens) {
    for (const m of css.matchAll(/var\(\s*(--[\w-]+)/g)) {
      if (!tokens.has(m[1]) && !local.has(m[1])) {
        f.errors.push(`${where}:${lineOf(m.index)} 设计变量 ${m[1]} 不存在：先在 tokens.css 里定义，或换成已有的变量`);
      }
    }
  }
  const refs = [
    ...css.matchAll(/@import\s+(?:url\()?["']([^"']+)["']/g),
    ...css.matchAll(/composes\s*:[^;]*?from\s+["']([^"']+)["']/g),
  ];
  for (const m of refs) {
    const target = path.resolve(path.dirname(file), m[1]);
    if (!m[1].startsWith("./") || !target.startsWith(room.dir + path.sep)) {
      f.errors.push(`${where}:${lineOf(m.index)} 样式引用了房间以外的文件 ${m[1]}：共用样式请做成 shared 层的组件`);
    }
  }
  for (const m of css.matchAll(/\b(margin|padding|gap|font-size|border-radius)(-[a-z]+)?\s*:\s*([^;}]+)/g)) {
    if (/(^|\s)-?\d*\.?\d+(px|rem|em)\b/.test(m[3])) {
      f.warnings.push(
        `${where}:${lineOf(m.index)} ${m[1]}${m[2] ?? ""} 写了固定数值：优先用 var(--space-…) / var(--font-size-…) / var(--radius-…)`,
      );
    }
  }
  for (const m of css.matchAll(/(?<![-\w])width\s*:\s*(\d+)px\b/g)) {
    if (Number(m[1]) > 400) {
      f.warnings.push(
        `${where}:${lineOf(m.index)} 写死了大宽度 width: ${m[1]}px：改用 max-width 配合 100%，小屏才不会撑破`,
      );
    }
  }
}

function componentNames(ast) {
  const out = [];
  const pascal = (n) => /^[A-Z][A-Za-z0-9]*$/.test(n ?? "");
  for (let st of ast.program.body) {
    if (st.type === "ExportNamedDeclaration" || st.type === "ExportDefaultDeclaration") st = st.declaration;
    if (!st) continue;
    if (st.type === "FunctionDeclaration" && pascal(st.id?.name)) out.push(st.id.name);
    if (st.type === "VariableDeclaration") {
      for (const d of st.declarations) if (pascal(d.id?.name) && d.init) out.push(d.id.name);
    }
  }
  return out;
}

/** 扫描一间房：行数、CSS 规则、跨房引用、动态导入、颜色字面量。 */
function analyze(ws, room, facades, ctx) {
  const f = {
    lines: 0,
    testLines: 0,
    exports: facades.get(room.name)?.exports ?? [],
    deps: new Set(),
    components: [],
    errors: [],
    warnings: [],
    doc: null,
    api: "",
  };
  for (const file of walk(room.dir)) {
    const ext = path.extname(file);
    if (!CODE_EXT.includes(ext) && ext !== ".css") continue;
    const where = rel(file);
    const isTest = TEST_RE.test(file) || where.split("/").includes("__tests__");
    const text = read(file);
    const n = nonBlank(text);
    if (isTest) f.testLines += n;
    else f.lines += n;
    if (ext === ".css") {
      checkCss(file, text, room, f, ctx.tokens);
      continue;
    }
    if (!isTest && (ext === ".tsx" || ext === ".jsx") && n > ws.cfg.maxComponentLines) {
      f.warnings.push(`${where} 有 ${n} 行（> ${ws.cfg.maxComponentLines}）：组件太胖，按区块拆成小组件或抽出 hook`);
    }
    if (isTest && /\.toMatch(Inline)?Snapshot\(/.test(text)) {
      f.errors.push(`${where} 用了快照测试：快照又大又没人读，改成断言用户看得到的文字和状态`);
    }
    let ast;
    try {
      ast = parseCode(file, text);
    } catch (e) {
      f.errors.push(`${where} 解析失败：${e.message}`);
      continue;
    }
    if (!isTest && (ext === ".tsx" || ext === ".jsx")) f.components.push(...componentNames(ast));
    scanImports(ws, room, file, ast, isTest, facades, ctx, f);
  }
  const doc = path.join(room.dir, "ROOM.md");
  f.doc = isFile(doc) ? read(doc) : null;
  return f;
}

function scanImports(ws, room, file, ast, isTest, facades, ctx, f) {
  const where = rel(file);
  const err = (line, msg) => f.errors.push(`${where}:${line} ${msg}`);
  const namespaces = new Map();

  const use = (spec, names, line) => {
    const r = resolveSpec(spec, file, ctx.aliases);
    if (r.kind === "builtin") return err(line, `前端代码不能用 Node 内置模块 ${spec}`);
    if (r.kind === "package") {
      if (!ctx.pkgDeps.has(r.name)) err(line, `引用了没装的包 ${r.name}（package.json 里没有）`);
      return null;
    }
    if (r.kind !== "file") return null;
    const owner = ws.owner(r.path);
    if (owner === room) return null;
    if (!owner) {
      err(line, `房间里不要引用房间以外的文件（${rel(r.path)}）：共用的东西请放进 shared 层的房间`);
      return null;
    }
    f.deps.add(owner.name);
    const facade = facades.get(owner.name);
    if (!facade || r.path !== facade.file) {
      err(
        line,
        `绕过大门：${rel(r.path)} 是 ${owner.tag} 的内部文件，只能 import { … } from "@/${owner.layer}/${owner.name}"`,
      );
      return null;
    }
    for (const n of names) {
      if (!n.startsWith("*") && !facade.exports.includes(n)) {
        err(line, `\`${n}\` 不是 ${owner.tag} 的对外接口（只能用它 index.ts 导出的名字）`);
      }
    }
    return owner;
  };

  const literal = (node) => {
    if (node?.type === "StringLiteral") return node.value;
    if (node?.type === "TemplateLiteral" && node.expressions.length === 0) return node.quasis[0].value.cooked;
    return null;
  };

  visit(ast.program, (node) => {
    const line = node.loc?.start.line ?? 0;
    switch (node.type) {
      case "ImportDeclaration": {
        const names = [];
        let ns = null;
        for (const sp of node.specifiers) {
          if (sp.type === "ImportSpecifier") names.push(nameOf(sp.imported));
          else if (sp.type === "ImportDefaultSpecifier") names.push("default");
          else if (sp.type === "ImportNamespaceSpecifier") {
            names.push("*");
            ns = sp.local.name;
          }
        }
        const owner = use(node.source.value, names, line);
        if (owner && ns) namespaces.set(ns, owner);
        break;
      }
      case "ExportNamedDeclaration":
      case "ExportAllDeclaration":
        if (node.source) {
          const names = (node.specifiers ?? []).map((sp) => (sp.local ? nameOf(sp.local) : "*"));
          use(node.source.value, node.type === "ExportAllDeclaration" ? ["*"] : names, line);
        }
        break;
      case "ImportExpression":
      case "CallExpression": {
        const isDynamic = node.type === "ImportExpression" || node.callee?.type === "Import";
        if (isDynamic) {
          const arg = node.type === "ImportExpression" ? node.source : node.arguments[0];
          const spec = literal(arg);
          if (spec === null) err(line, "import() 只能写字面量路径：动态拼出来的路径没法检查边界");
          else use(spec, ["*"], line);
        } else if (node.callee?.type === "Identifier" && node.callee.name === "require") {
          err(line, "前端代码用 import，不要用 require");
        } else if (
          node.callee?.type === "MemberExpression" &&
          node.callee.object?.type === "MetaProperty" &&
          ["glob", "globEager"].includes(nameOf(node.callee.property))
        ) {
          const arg = node.arguments[0];
          const patterns = arg?.type === "ArrayExpression" ? arg.elements.map(literal) : [literal(arg)];
          if (!patterns.length || patterns.some((p) => p === null || !p.startsWith("./") || p.includes(".."))) {
            err(line, "import.meta.glob 只能匹配本房间里的文件（以 ./ 开头的字面量）");
          }
        }
        break;
      }
      case "StringLiteral":
        if (!isTest && COLOR_LITERAL.test(node.value)) {
          err(line, `代码里写了颜色 "${node.value}"：颜色只能来自设计变量，写进 CSS Modules`);
        }
        break;
      case "TemplateLiteral":
        if (!isTest && node.expressions.length === 0 && COLOR_LITERAL.test(node.quasis[0].value.cooked ?? "")) {
          err(line, `代码里写了颜色 "${node.quasis[0].value.cooked}"：颜色只能来自设计变量，写进 CSS Modules`);
        }
        break;
      case "JSXOpeningElement": {
        const tag = node.name?.type === "JSXIdentifier" ? node.name.name : null;
        if (!isTest && tag && ["div", "span", "p", "li", "section", "article", "img"].includes(tag)) {
          const attrs = new Set(node.attributes.filter((a) => a.type === "JSXAttribute").map((a) => nameOf(a.name)));
          if (attrs.has("onClick") && !attrs.has("onKeyDown") && !attrs.has("onKeyUp")) {
            err(line, `不要给 <${tag}> 直接绑 onClick（键盘进不去、没焦点态）：改用 <button type="button">`);
          }
        }
        break;
      }
      case "MemberExpression":
        if (node.object?.type === "Identifier" && namespaces.has(node.object.name)) {
          const owner = namespaces.get(node.object.name);
          const prop = node.computed ? null : nameOf(node.property);
          if (prop === null) err(line, `不要用 ${node.object.name}[…] 动态访问 ${owner.tag}：直接写它导出的名字`);
          else if (!facades.get(owner.name)?.exports.includes(prop)) {
            err(line, `\`${node.object.name}.${prop}\` 不是 ${owner.tag} 的对外接口`);
          }
        }
        break;
    }
  });
}

/** src/ 下房间以外的文件（main.tsx、test-setup.ts）引用房间时也只能走大门。 */
function scanEntries(ws, facades, ctx) {
  const errors = [];
  for (const file of walk(path.join(ROOT, ws.cfg.src))) {
    if (ws.owner(file) || !CODE_EXT.includes(path.extname(file))) continue;
    let ast;
    try {
      ast = parseCode(file, read(file));
    } catch (e) {
      errors.push(`${rel(file)} 解析失败：${e.message}`);
      continue;
    }
    for (const st of ast.program.body) {
      if (st.type !== "ImportDeclaration") continue;
      const r = resolveSpec(st.source.value, file, ctx.aliases);
      if (r.kind !== "file") continue;
      const owner = ws.owner(r.path);
      if (owner && r.path !== facades.get(owner.name)?.file) {
        errors.push(`${rel(file)}:${st.loc.start.line} 绕过大门：${rel(r.path)} 是 ${owner.tag} 的内部文件`);
      }
    }
  }
  return errors;
}

// ───────────────────────── 接口指纹 ─────────────────────────

const astCache = new Map();
function cachedAst(file) {
  if (!astCache.has(file)) {
    try {
      const text = read(file);
      astCache.set(file, { text, ast: parseCode(file, text) });
    } catch {
      astCache.set(file, null);
    }
  }
  return astCache.get(file);
}

/** 源码片段去掉注释、压缩空白：改注释和换行不算改接口。 */
function snippet(entry, start, end) {
  let out = "";
  let pos = start;
  for (const c of entry.ast.comments ?? []) {
    if (c.end <= start || c.start >= end) continue;
    out += entry.text.slice(pos, Math.max(pos, c.start));
    pos = Math.min(end, c.end);
  }
  out += entry.text.slice(pos, end);
  return out.replace(/\s+/g, " ").trim();
}

function findDecl(file, name, depth = 0) {
  const entry = file && cachedAst(file);
  if (!entry || depth > 5) return "?";
  for (const raw of entry.ast.program.body) {
    let st = raw;
    if (raw.type === "ExportDefaultDeclaration") {
      if (name !== "default") continue;
      st = raw.declaration;
    } else if (raw.type === "ExportNamedDeclaration" && raw.declaration) {
      st = raw.declaration;
    }
    if (raw.type === "ExportNamedDeclaration" && raw.source) {
      for (const sp of raw.specifiers) {
        if (nameOf(sp.exported) === name) {
          return findDecl(resolveSpec(raw.source.value, file, []).path, nameOf(sp.local), depth + 1);
        }
      }
      continue;
    }
    if (raw.type === "ImportDeclaration" && raw.source.value.startsWith(".")) {
      for (const sp of raw.specifiers) {
        if (sp.type === "ImportSpecifier" && sp.local.name === name) {
          return findDecl(resolveSpec(raw.source.value, file, []).path, nameOf(sp.imported), depth + 1);
        }
      }
      continue;
    }
    const id = st.id?.name ?? (raw.type === "ExportDefaultDeclaration" ? "default" : null);
    if ((st.type === "FunctionDeclaration" || st.type === "TSDeclareFunction") && id === name) {
      return snippet(entry, st.start, st.body ? st.body.start : st.end);
    }
    if (st.type === "ClassDeclaration" && id === name) {
      const members = st.body.body
        .filter((m) => m.accessibility !== "private" && m.key?.type !== "PrivateName")
        .map((m) => snippet(entry, m.start, m.body?.start ?? m.value?.start ?? m.end));
      return `${snippet(entry, st.start, st.body.start)} { ${members.join("; ")} }`;
    }
    if (["TSInterfaceDeclaration", "TSTypeAliasDeclaration", "TSEnumDeclaration"].includes(st.type) && id === name) {
      return snippet(entry, st.start, st.end);
    }
    if (st.type === "VariableDeclaration") {
      for (const d of st.declarations) {
        if (d.id?.name !== name) continue;
        const init = d.init;
        if (init && ["ArrowFunctionExpression", "FunctionExpression"].includes(init.type)) {
          return `const ${snippet(entry, d.id.start, d.id.end)} = ${snippet(entry, init.start, init.body.start)}`;
        }
        if (init?.type === "CallExpression") {
          const head = snippet(entry, init.start, init.arguments[0]?.start ?? init.end);
          const fn = init.arguments[0];
          const sig =
            fn && ["ArrowFunctionExpression", "FunctionExpression"].includes(fn.type)
              ? snippet(entry, fn.start, fn.body.start)
              : "";
          return `const ${snippet(entry, d.id.start, d.id.end)} = ${head}${sig})`;
        }
        return `const ${snippet(entry, d.id.start, d.id.end)}`;
      }
    }
  }
  return "?";
}

function localTypes(room) {
  const types = new Map();
  for (const file of walk(room.dir)) {
    if (!CODE_EXT.includes(path.extname(file)) || TEST_RE.test(file)) continue;
    const entry = cachedAst(file);
    if (!entry) continue;
    for (const raw of entry.ast.program.body) {
      const st = raw.type === "ExportNamedDeclaration" && raw.declaration ? raw.declaration : raw;
      if (["TSInterfaceDeclaration", "TSTypeAliasDeclaration", "TSEnumDeclaration"].includes(st.type)) {
        types.set(st.id.name, snippet(entry, st.start, st.end));
      }
    }
  }
  return types;
}

/** 对外接口指纹：只看 index.ts 导出名字的签名，加上签名里用到的本房类型；
 *  room.json 的 interface 里声明的文件整份计入。函数体、注释、没导出的东西都不算。 */
function fingerprint(room, facade, f) {
  const entries = [`__exports__=${[...(facade?.exports ?? [])].sort().join(",")}`];
  for (const p of Array.isArray(room.meta.interface) ? room.meta.interface : []) {
    const file = path.resolve(room.dir, String(p));
    if (!file.startsWith(room.dir + path.sep)) f.errors.push(`room.json 的 interface 里 \`${p}\` 指向了房间以外`);
    else if (!isFile(file)) f.errors.push(`room.json 的 interface 里 \`${p}\` 不存在`);
    else {
      const entry = cachedAst(file);
      entries.push(`interface ${p} = ${entry ? snippet(entry, 0, entry.text.length) : read(file)}`);
    }
  }
  if (facade) {
    for (const [name, origin] of [...facade.origins].sort()) {
      entries.push(`${name} = ${findDecl(origin.file, origin.name)}`);
    }
  }
  const types = localTypes(room);
  const seen = new Set(facade?.exports ?? []);
  const queue = [...entries];
  while (queue.length) {
    for (const ident of queue.pop().match(/[A-Za-z_$][\w$]*/g) ?? []) {
      if (types.has(ident) && !seen.has(ident)) {
        seen.add(ident);
        entries.push(`type:${ident} = ${types.get(ident)}`);
        queue.push(types.get(ident));
      }
    }
  }
  return sha(entries.join("\n"));
}

// ───────────────────────── 体检 ─────────────────────────

function readPkg() {
  const pkg = readJson(path.join(ROOT, "package.json"));
  return { ...(pkg.dependencies ?? {}), ...(pkg.devDependencies ?? {}) };
}

function analyzeAll(ws) {
  astCache.clear();
  const pre = new Map();
  const facades = new Map();
  for (const r of ws.rooms) {
    const f = { errors: [], warnings: [] };
    pre.set(r.name, f);
    const facade = readFacade(r, f);
    if (facade) facades.set(r.name, facade);
  }
  const ctx = { aliases: loadAliases(), pkgDeps: new Set(Object.keys(readPkg())), tokens: loadTokens(ws) };
  const facts = ws.rooms.map((r) => {
    const f = analyze(ws, r, facades, ctx);
    f.errors.unshift(...pre.get(r.name).errors);
    f.api = fingerprint(r, facades.get(r.name), f);
    return f;
  });
  return { facts, facades, ctx };
}

const docHash = (f) => sha((f.doc ?? "").replace(/\s+/g, ""));

function testBudget(ws, room, f) {
  const ratio = typeof room.meta.test_ratio === "number" ? room.meta.test_ratio : ws.cfg.maxTestRatio;
  return [Math.max(ws.cfg.minTestBudget, Math.ceil(f.lines * ratio)), ratio];
}

function check(ws, analysis, useGit = true) {
  const { facts, facades, ctx } = analysis;
  const cfg = ws.cfg;
  const errors = [];
  const warnings = [];
  const lock = readLock();
  const seenIds = new Map();
  const sharedLayer = cfg.layers.includes("shared") ? "shared" : cfg.layers.at(-1);
  const sharedExports = new Map();
  for (const r of ws.rooms) {
    if (r.layer === sharedLayer) for (const e of facades.get(r.name)?.exports ?? []) sharedExports.set(e, r);
  }

  ws.rooms.forEach((room, i) => {
    const f = facts[i];
    const tag = room.tag;
    errors.push(...f.errors.map((e) => `${tag} ${e}`));
    warnings.push(...f.warnings.map((w) => `${tag} ${w}`));

    // 1. 房间护照 room.json
    if (room.metaError) {
      errors.push(`${tag} ${room.metaError}`);
      return;
    }
    for (const k of ["id", "title", "summary"]) if (!room.field(k)) errors.push(`${tag} room.json 的 ${k} 不能为空`);
    if (room.id) {
      if (!ID_RE.test(room.id)) errors.push(`${tag} 房间编号 \`${room.id}\` 请用大写字母开头的短编号，如 F2、P1`);
      if (seenIds.has(room.id)) errors.push(`${tag} 房间编号 \`${room.id}\` 和 ${seenIds.get(room.id)} 重复`);
      seenIds.set(room.id, room.rel);
    }
    if (!NAME_RE.test(room.name)) errors.push(`${tag} 房间目录名 \`${room.name}\` 请用小写字母加连字符`);
    const sameName = ws.rooms.filter((r) => r.name === room.name);
    if (sameName.length > 1 && sameName[0] !== room) {
      errors.push(`${tag} 房间名 \`${room.name}\` 和 ${sameName[0].rel} 重复（depends 按名字引用，必须全仓唯一）`);
    }
    for (const k of ["why", "owns", "not_owns"]) {
      if (!String(room.meta.division?.[k] ?? "").trim()) {
        errors.push(
          `${tag} room.json 的 division.${k} 未填写（why=为什么单独拆 / owns=负责什么 / not_owns=不负责什么）`,
        );
      }
    }
    if (JSON.stringify(room.meta).includes(PLACEHOLDER)) errors.push(`${tag} room.json 还有「${PLACEHOLDER}」，请写完`);

    // 2. 速读卡 ROOM.md
    if (f.doc === null) errors.push(`${tag} 缺少 ROOM.md`);
    else {
      const chars = f.doc.replace(/\s+/g, "").length;
      const bytes = Buffer.byteLength(f.doc, "utf8");
      if (!chars) errors.push(`${tag} ROOM.md 是空的`);
      if (chars > cfg.maxDocChars || bytes > cfg.maxDocBytes) {
        errors.push(
          `${tag} ROOM.md 太长（${chars} 字 / ${bytes} B，上限 ${cfg.maxDocChars} 字 / ${cfg.maxDocBytes} B）`,
        );
      }
      if (f.doc.includes(PLACEHOLDER)) errors.push(`${tag} ROOM.md 还是模板（含「${PLACEHOLDER}」），请写完四段`);
    }

    // 3. 连接对账：真实 import 和 room.json 的 depends 必须一致
    const declared = new Set(room.depends);
    for (const n of declared) if (!ws.byName(n)) errors.push(`${tag} depends 里的 \`${n}\` 不是已知房间`);
    for (const n of f.deps)
      if (!declared.has(n)) errors.push(`${tag} 用了 ${ws.byName(n).tag}，但 room.json 的 depends 没写 \`${n}\``);
    for (const n of declared)
      if (ws.byName(n) && !f.deps.has(n)) warnings.push(`${tag} depends 写了 \`${n}\` 但代码里没用到`);

    // 4. 依赖方向：只能往后面的层指；隔离层里的房间互不引用
    const mine = ws.layerIndex(room.layer);
    for (const n of new Set([...declared, ...f.deps])) {
      const d = ws.byName(n);
      if (!d) continue;
      const theirs = ws.layerIndex(d.layer);
      if (theirs < mine) {
        errors.push(
          `${tag} 反向依赖：\`${room.layer}\` 层不能依赖 \`${d.layer}\` 层的 ${d.tag}（方向见 rooms.config.json 的 layers）`,
        );
      } else if (theirs === mine && cfg.isolated.has(room.layer)) {
        errors.push(
          `${tag} 同层引用：\`${room.layer}\` 层的房间不能互相引用（${d.tag}），需要组合请在上一层的房间里拼`,
        );
      }
    }

    // 5. 体量与组件
    if (f.lines > cfg.maxRoomLines && !room.field("waive_size")) {
      warnings.push(
        `${tag} 代码已有 ${f.lines} 行（> ${cfg.maxRoomLines}）：考虑按职责拆房；确属高内聚可在 room.json 写 waive_size`,
      );
    }
    if (room.layer !== sharedLayer) {
      for (const c of new Set(f.components)) {
        if (sharedExports.has(c)) {
          warnings.push(`${tag} 组件 ${c} 和 ${sharedExports.get(c).tag} 导出的同名：先看能不能直接复用，别重复造`);
        }
      }
    }

    // 6. 测试预算：测试不是保命符，只验证大门的行为
    if ("test_ratio" in room.meta && !room.field("test_ratio_reason")) {
      errors.push(`${tag} 写了 test_ratio 就必须写 test_ratio_reason（这间房为什么需要更多测试）`);
    }
    const [budget, ratio] = testBudget(ws, room, f);
    if (f.testLines > budget) {
      errors.push(
        `${tag} 测试 ${f.testLines} 行，超出预算 ${budget} 行（正式代码 ${f.lines} 行 × ${ratio}，保底 ${cfg.minTestBudget}）：` +
          "合并重复用例、删掉测内部实现的测试，只留「大门行为 + ROOM.md 里的边界」；确实需要就在 room.json 写 test_ratio 和 test_ratio_reason",
      );
    }

    // 7. 接口变了，速读卡必须跟上
    const prev = lock[room.id];
    if (!prev) errors.push(`${tag} 新房间还没登记：写好 ROOM.md 后运行 node tools/rooms.mjs lock`);
    else {
      const apiChanged = prev.api !== f.api;
      const docChanged = prev.doc !== docHash(f);
      if (apiChanged && !docChanged) {
        errors.push(`${tag} 对外接口变了，但 ROOM.md 没动：先更新速读卡，再运行 node tools/rooms.mjs lock`);
      } else if (apiChanged) {
        errors.push(`${tag} 对外接口和 ROOM.md 都改了：确认速读卡准确后运行 node tools/rooms.mjs lock`);
      } else if (docChanged) {
        warnings.push(`${tag} ROOM.md 改了：运行 node tools/rooms.mjs lock 同步登记`);
      }
    }
  });

  // 8. 循环依赖（隔离层已经拦住大部分，非隔离层也不允许成环）
  const cycle = findCycle(ws, facts);
  if (cycle.length) errors.push(`循环依赖：${cycle.join(" → ")}`);
  for (const id of Object.keys(lock)) {
    if (!seenIds.has(id)) warnings.push(`${LOCK_FILE} 里的 ${id} 已不存在：运行 node tools/rooms.mjs lock 清理`);
  }

  // 9. 入口文件也只能走大门；层目录里不能有散落代码
  errors.push(...scanEntries(ws, facades, ctx));
  for (const layer of cfg.layers) {
    const ldir = path.join(ROOT, cfg.src, layer);
    if (!isDir(ldir)) continue;
    for (const e of fs.readdirSync(ldir, { withFileTypes: true })) {
      const p = path.join(ldir, e.name);
      if (e.isDirectory() && !isFile(path.join(p, "room.json")) && walk(p).length) {
        warnings.push(`${rel(p)} 有文件但没有 room.json：它不是房间，不受门禁保护`);
      } else if (e.isFile()) {
        warnings.push(`${rel(p)} 直接放在层目录下：代码请放进房间`);
      }
    }
  }

  // 10. 依赖白名单：每个 npm 包都要登记用途
  const pkgDeps = readPkg();
  for (const name of Object.keys(pkgDeps)) {
    if (!String(cfg.dependencies[name] ?? "").trim()) {
      errors.push(
        `依赖 ${name} 没在 rooms.config.json 的 dependencies 登记用途：先确认现有依赖和浏览器原生 API 做不到，再写一句理由`,
      );
    }
  }
  for (const name of Object.keys(cfg.dependencies)) {
    if (!(name in pkgDeps)) warnings.push(`rooms.config.json 登记了 ${name}，但 package.json 里没有：删掉这条`);
  }

  // 11. MAP.md 必须是最新的
  const mapPath = path.join(ROOT, MAP_FILE);
  if ((isFile(mapPath) ? read(mapPath).replace(/\r\n/g, "\n") : "") !== renderMap(ws, analysis)) {
    errors.push(`${MAP_FILE} 过期：运行 node tools/rooms.mjs map，并把 ${MAP_FILE} 一起提交`);
  }

  // 12. 密钥
  errors.push(...scanSecrets(ROOT, useGit));
  return { errors, warnings };
}

function findCycle(ws, facts) {
  const edges = new Map(
    ws.rooms.map((r, i) => [r.name, [...new Set([...r.depends, ...facts[i].deps])].filter(ws.byName)]),
  );
  const state = new Map();
  const stack = [];
  const dfs = (n) => {
    state.set(n, 1);
    stack.push(n);
    for (const m of edges.get(n) ?? []) {
      if (state.get(m) === 1) return [...stack.slice(stack.indexOf(m)), m].map((x) => ws.byName(x).id || x);
      if (!state.has(m)) {
        const found = dfs(m);
        if (found.length) return found;
      }
    }
    stack.pop();
    state.set(n, 2);
    return [];
  };
  for (const r of ws.rooms) {
    if (!state.has(r.name)) {
      const found = dfs(r.name);
      if (found.length) return found;
    }
  }
  return [];
}

function readLock() {
  const p = path.join(ROOT, LOCK_FILE);
  if (!isFile(p)) return {};
  try {
    return readJson(p);
  } catch {
    return {};
  }
}

// ───────────────────────── 密钥扫描 ─────────────────────────

const B = "(?<![A-Za-z0-9_-])";
const SECRET_RULES = [
  ["sk- 开头的 API Key（OpenAI / Anthropic 等）", new RegExp(`${B}sk-[A-Za-z0-9_-]{20,}`, "g")],
  ["GitHub Token", new RegExp(`${B}gh[pousr]_[A-Za-z0-9]{36}(?![A-Za-z0-9])`, "g")],
  ["GitHub 细粒度 Token", new RegExp(`${B}github_pat_[A-Za-z0-9_]{22,}`, "g")],
  ["AWS Access Key", new RegExp(`${B}AKIA[0-9A-Z]{16}(?![0-9A-Z])`, "g")],
  ["Google API Key", new RegExp(`${B}AIza[0-9A-Za-z_-]{35}(?![0-9A-Za-z_-])`, "g")],
  ["Slack Token", new RegExp(`${B}xox[bpa]-[A-Za-z0-9-]{10,}`, "g")],
];
// 拆开写，免得本文件自己被当成私钥
const PK_HEAD = `${"-".repeat(5)}BEGIN`;
const PK_TAIL = `PRIVATE KEY${"-".repeat(5)}`;
const PLACEHOLDERS = ["your", "example", "placeholder", "dummy", "xxxx", "fake", "redacted", "sample", "changeme"];

function findSecrets(text) {
  const out = [];
  for (const [label, rx] of SECRET_RULES) {
    for (const m of text.matchAll(rx)) {
      if (!PLACEHOLDERS.some((p) => m[0].toLowerCase().includes(p))) out.push([label, `${m[0].slice(0, 8)}…`]);
    }
  }
  if (text.split(/\r?\n/).some((l) => l.includes(PK_HEAD) && l.includes(PK_TAIL)))
    out.push(["私钥", "BEGIN … PRIVATE KEY"]);
  return out;
}

/** Vite 的 .env / .env.production 放的是会打进前端包的公开配置，可以提交；*.local 才是本地私密配置。 */
function forbiddenName(relPath) {
  const name = relPath.split("/").at(-1).toLowerCase();
  return (
    /^\.env(\..+)?\.local$/.test(name) ||
    [".pem", ".key", ".p12", ".pfx"].some((e) => name.endsWith(e)) ||
    ["id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"].includes(name)
  );
}

function scanSecrets(root, useGit) {
  let files = null;
  if (useGit) {
    const r = spawnSync("git", ["ls-files", "-z", "--cached", "--others", "--exclude-standard"], {
      cwd: root,
      maxBuffer: 32 * 1024 * 1024,
    });
    if (r.status === 0) {
      files = [...new Set(r.stdout.toString("utf8").split("\0").filter(Boolean))]
        .filter((n) => !n.split("/").some((seg) => SKIP_DIRS.has(seg)))
        .map((n) => path.join(root, n))
        .filter(isFile);
    }
  }
  files ??= walk(root);
  const out = [];
  for (const p of files) {
    const r = path.relative(root, p).split(path.sep).join("/");
    if (forbiddenName(r)) {
      out.push(`${r} 是密钥 / 本地私密配置，不要提交`);
      continue;
    }
    if (fs.statSync(p).size > 1024 * 1024) continue;
    const data = fs.readFileSync(p);
    if (data.includes(0)) continue;
    for (const [label, shown] of findSecrets(data.toString("utf8"))) {
      out.push(`${r} 疑似包含真实${label}（${shown}），请移出仓库，改用环境变量`);
    }
  }
  return out;
}

// ───────────────────────── 地图 ─────────────────────────

function renderMap(ws, { facts }) {
  const cfg = ws.cfg;
  const out = [
    `# ${cfg.project} · 房间地图`,
    "",
    "> 由 `node tools/rooms.mjs map` 生成，不要手改。",
    "> AI 先读这里定位房间，再读该房间的 `ROOM.md` 和 `index.ts`（= 它的全部对外接口）。",
    "> 要新组件先看 shared 层有没有现成的。",
    "",
  ];
  for (const layer of cfg.layers) {
    const iso = cfg.isolated.has(layer) ? "（同层互不引用）" : "";
    out.push(`## \`${layer}/\` — ${cfg.labels[layer] ?? ""}${iso}`, "");
    const rows = ws.rooms.map((r, i) => [r, facts[i]]).filter(([r]) => r.layer === layer);
    if (!rows.length) {
      out.push(`_暂无房间：\`node tools/rooms.mjs new ${layer}/<名字> --id <编号> --title <中文名>\`_`, "");
      continue;
    }
    out.push("| ID | 房间 | 引用路径 | 依赖 | 对外接口 | 一句话职责 |", "| :-- | :-- | :-- | :-- | :-- | :-- |");
    for (const [r, f] of rows) {
      const deps =
        [...new Set([...r.depends, ...f.deps])]
          .sort()
          .map((d) => ws.byName(d))
          .filter(Boolean)
          .map((d) => `\`${d.id}\``)
          .join(", ") || "-";
      const api = f.exports.map((e) => `\`${e}\``).join(", ") || "-";
      const summary = r.field("summary").replace(/\|/g, "\\|").replace(/\n/g, " ");
      out.push(`| \`${r.id}\` | ${r.title} | \`@/${r.layer}/${r.name}\` | ${deps} | ${api} | ${summary} |`);
    }
    out.push("");
  }
  if (ws.rooms.length) {
    out.push("## 依赖图", "", "```mermaid", "flowchart LR");
    for (const r of ws.rooms) out.push(`    ${r.id || r.name}["${r.id} ${r.title}"]`);
    ws.rooms.forEach((r, i) => {
      for (const d of [...new Set([...r.depends, ...facts[i].deps])].sort()) {
        const t = ws.byName(d);
        if (t) out.push(`    ${r.id || r.name} --> ${t.id || t.name}`);
      }
    });
    out.push("```", "");
  }
  return out.join("\n");
}

// ───────────────────────── 命令 ─────────────────────────

function cmdMap() {
  const ws = load();
  const text = renderMap(ws, analyzeAll(ws));
  const p = path.join(ROOT, MAP_FILE);
  if ((isFile(p) ? read(p).replace(/\r\n/g, "\n") : "") !== text) {
    writeText(p, text);
    console.log(`已刷新 ${MAP_FILE}（${ws.rooms.length} 间房）`);
  } else console.log(`${MAP_FILE} 已是最新`);
}

function cmdCheck(useGit = true) {
  const t0 = performance.now();
  const ws = load();
  const analysis = analyzeAll(ws);
  const { errors, warnings } = check(ws, analysis, useGit);
  console.log(`=== 房间体检 · ${ws.rooms.length} 间房 ===`);
  ws.rooms.forEach((r, i) => {
    const f = analysis.facts[i];
    const [budget] = testBudget(ws, r, f);
    console.log(
      `  ${r.id.padEnd(4)} ${r.title.padEnd(8)} ${r.rel.padEnd(24)} 代码 ${String(f.lines).padStart(5)} 行 · 测试 ${String(f.testLines).padStart(4)}/${budget} 行`,
    );
  });
  for (const e of errors) {
    console.log(`[阻断] ${e}`);
    if (process.env.GITHUB_ACTIONS) console.log(`::error::${e}`);
  }
  for (const w of warnings) console.log(`[黄灯] ${w}`);
  const secs = ((performance.now() - t0) / 1000).toFixed(2);
  if (errors.length) throw new Fail(`结论：未通过，${errors.length} 处阻断`);
  console.log(`结论：通过（${warnings.length} 条黄灯，${secs}s）`);
}

function cmdLock(force) {
  const ws = load();
  const { facts } = analyzeAll(ws);
  const old = readLock();
  const refused = [];
  const entries = {};
  ws.rooms.forEach((r, i) => {
    const f = facts[i];
    if (!r.id) {
      refused.push(`${r.rel} 缺少 room.json 的 id`);
      return;
    }
    if (f.doc === null) refused.push(`${r.tag} 缺少 ROOM.md`);
    else if (f.doc.includes(PLACEHOLDER)) refused.push(`${r.tag} 的 ROOM.md 还是模板`);
    const prev = old[r.id];
    if (prev && prev.api !== f.api && prev.doc === docHash(f) && !force) {
      refused.push(`${r.tag} 对外接口变了但 ROOM.md 没改。先更新速读卡；确实不影响说明时用 lock --force`);
    }
    entries[r.id] = { api: f.api, doc: docHash(f) };
  });
  if (refused.length) throw new Fail(`没有登记：\n  - ${refused.join("\n  - ")}`);
  const sorted = Object.fromEntries(Object.entries(entries).sort(([a], [b]) => a.localeCompare(b)));
  writeText(path.join(ROOT, LOCK_FILE), `${JSON.stringify(sorted, null, 2)}\n`);
  console.log(`已登记 ${Object.keys(entries).length} 间房到 ${LOCK_FILE}`);
}

function runNode(binRel, args, msg, cwd = ROOT) {
  const bin = path.join(ROOT, binRel);
  if (!isFile(bin)) throw new Fail(`找不到 ${binRel}：先运行 pnpm install`);
  const r = spawnSync(process.execPath, [bin, ...args], { cwd, stdio: "inherit" });
  if (r.status !== 0)
    throw new Fail(
      r.error ? `${msg}（${r.error.message}）` : `${msg}（exit=${r.status} signal=${r.signal ?? "none"}）`,
    );
}

function git(args, cwd = ROOT) {
  const r = spawnSync("git", ["-c", "core.quotepath=false", ...args], {
    cwd,
    encoding: "utf8",
    maxBuffer: 32 * 1024 * 1024,
  });
  return r.status === 0 ? r.stdout : null;
}

function existsAny(p) {
  try {
    fs.lstatSync(p);
    return true;
  } catch {
    return false;
  }
}

/** 提交前门禁：只看暂存区。MAP.md 过期时直接拦下，不替你偷偷 git add。 */
function cmdGate(lint) {
  const t0 = performance.now();
  const top = git(["rev-parse", "--show-toplevel"])?.trim();
  const prefix = git(["rev-parse", "--show-prefix"])?.trim() ?? "";
  if (!top) throw new Fail("git rev-parse 失败：当前目录是 git 仓库吗？");
  const snap = fs.mkdtempSync(path.join(os.tmpdir(), "ai-room-gate-"));
  const link = path.join(snap, prefix, "node_modules");
  let linked = false;
  try {
    const out = spawnSync(
      "git",
      ["checkout-index", "--all", "--force", `--prefix=${snap.split(path.sep).join("/")}/`],
      {
        cwd: top,
        encoding: "utf8",
      },
    );
    if (out.status !== 0) throw new Fail(`导出暂存区失败：${out.stderr.trim()}`);
    const project = path.join(snap, prefix);
    const tool = path.join(project, "tools", "rooms.mjs");
    if (!isFile(tool)) throw new Fail("暂存区里没有 tools/rooms.mjs：请先 git add tools/rooms.mjs");
    const nm = path.join(ROOT, "node_modules");
    if (isDir(nm) && !existsAny(link)) {
      fs.symlinkSync(fs.realpathSync(nm), link, "junction");
      linked = true;
    }
    console.log("[gate] 检查暂存区快照（未暂存的改动不参与）");
    const r = spawnSync(process.execPath, [tool, "check", "--no-git"], { cwd: project, stdio: "inherit" });
    if (r.status !== 0) throw new Fail("暂存区体检没过");
    if (lint)
      runNode(
        BIN.biome,
        ["check", "."],
        "暂存的代码 biome check 没过：运行 pnpm biome check --write 后重新 git add",
        project,
      );
  } finally {
    // 先拆掉指向真实 node_modules 的链接，再删快照，绝不碰真实依赖
    if (linked) {
      try {
        fs.unlinkSync(link);
      } catch {
        try {
          fs.rmdirSync(link);
        } catch {}
      }
    }
    fs.rmSync(snap, { recursive: true, force: true });
  }
  console.log(`[gate] 通过（${((performance.now() - t0) / 1000).toFixed(2)}s）`);
}

function changedFiles(base) {
  const diff = git(["diff", "--name-only", "--relative", "HEAD"]);
  const others = git(["ls-files", "--others", "--exclude-standard"]);
  if (diff === null || others === null) return null;
  let files = [...diff.split("\n"), ...others.split("\n")];
  if (base) {
    const extra = git(["diff", "--name-only", "--relative", `${base}...HEAD`]);
    if (extra === null) return null;
    files = files.concat(extra.split("\n"));
  }
  return [...new Set(files.map((s) => s.trim()).filter(Boolean))].sort();
}

function testPlan(ws, facts, changed) {
  const hit = new Set();
  let tools = false;
  const srcPrefix = `${ws.cfg.src}/`;
  for (const p of changed) {
    if (ROOT_CONFIGS.has(p)) return { all: `根配置 ${p} 变了` };
    if (p.startsWith("tools/")) {
      tools = true;
      continue;
    }
    const room = ws.rooms.find((r) => p.startsWith(`${r.rel}/`));
    if (room) hit.add(room.name);
    else if (p.startsWith(srcPrefix) && /\.(tsx?|jsx?|css)$/.test(p)) return { all: `入口或全局文件 ${p} 变了` };
  }
  const dependents = new Map();
  ws.rooms.forEach((r, i) => {
    for (const d of new Set([...r.depends, ...facts[i].deps])) {
      if (!dependents.has(d)) dependents.set(d, new Set());
      dependents.get(d).add(r.name);
    }
  });
  const todo = [...hit];
  while (todo.length) {
    for (const d of dependents.get(todo.pop()) ?? []) {
      if (!hit.has(d)) {
        hit.add(d);
        todo.push(d);
      }
    }
  }
  return { all: "", rooms: ws.rooms.filter((r) => hit.has(r.name)), tools };
}

function toolTests() {
  const dir = path.join(ROOT, "tools");
  if (!isDir(dir)) return [];
  return fs
    .readdirSync(dir)
    .filter((f) => /\.test\.[cm]?js$/.test(f))
    .sort()
    .map((f) => `tools/${f}`);
}

/** 只测受影响的房间：本地和 AI 默认用这个；全量测试交给 --all 和 CI。 */
function cmdTest(args) {
  const i = args.indexOf("--base");
  const base = i >= 0 ? args[i + 1] : null;
  const ws = load();
  let plan;
  if (args.includes("--all")) plan = { all: "指定了 --all" };
  else {
    const changed = changedFiles(base);
    plan =
      changed === null
        ? { all: "拿不到 git 改动（不是 git 仓库或还没有提交）" }
        : testPlan(ws, analyzeAll(ws).facts, changed);
  }
  const runs = [];
  const tfiles = toolTests();
  if (plan.all) {
    console.log(`[test] 跑全部：${plan.all}`);
    runs.push(["vitest", ["run", "--passWithNoTests"]]);
    if (tfiles.length) runs.push(["node-test", ["--test", ...tfiles]]);
  } else if (!plan.rooms.length && !plan.tools) {
    console.log("[test] 改动没有涉及任何房间或 tools/，不用跑测试");
    return;
  } else {
    console.log(`[test] 将测试：${[...plan.rooms.map((r) => r.id), ...(plan.tools ? ["tools"] : [])].join(" ")}`);
    if (plan.rooms.length) runs.push(["vitest", ["run", "--passWithNoTests", ...plan.rooms.map((r) => r.rel)]]);
    if (plan.tools && tfiles.length) runs.push(["node-test", ["--test", ...tfiles]]);
  }
  for (const [kind, a] of runs) console.log(`[test] ${kind === "vitest" ? "vitest" : "node"} ${a.join(" ")}`);
  if (args.includes("--dry-run")) return;
  for (const [kind, a] of runs) {
    if (kind === "vitest") runNode(BIN.vitest, a, "测试没过");
    else if (spawnSync(process.execPath, a, { cwd: ROOT, stdio: "inherit" }).status !== 0)
      throw new Fail("施工工具的回归测试没过");
  }
}

function cmdHooks() {
  const dir = path.join(ROOT, ".githooks");
  fs.mkdirSync(dir, { recursive: true });
  const hook = path.join(dir, "pre-commit");
  writeText(
    hook,
    "#!/bin/sh\n# 由 node tools/rooms.mjs hooks 安装：提交前检查暂存区。\nexec node tools/rooms.mjs gate\n",
  );
  fs.chmodSync(hook, 0o755);
  if (git(["config", "core.hooksPath", ".githooks"]) === null) throw new Fail("git config 失败：请先 git init");
  console.log("已启用 .githooks/pre-commit（core.hooksPath = .githooks）");
}

function cmdCi() {
  console.log("[ci] 1/6 biome check");
  runNode(BIN.biome, ["check", "."], "biome check 没过：运行 pnpm biome check --write");
  console.log("[ci] 2/6 tsc");
  runNode(BIN.tsc, ["-p", "."], "类型检查没过");
  console.log("[ci] 3/6 rooms check");
  cmdCheck();
  console.log("[ci] 4/6 vitest");
  runNode(BIN.vitest, ["run"], "测试没过");
  const tfiles = toolTests();
  if (tfiles.length) {
    console.log("[ci] 5/6 tools regression tests");
    if (spawnSync(process.execPath, ["--test", ...tfiles], { cwd: ROOT, stdio: "inherit" }).status !== 0) {
      throw new Fail("施工工具的回归测试没过");
    }
  }
  console.log("[ci] 6/6 vite build");
  runNode(BIN.vite, ["build"], "构建没过");
}

// ───────────────────────── 脚手架 ─────────────────────────

const pascal = (s) => s.replace(/(^|-)([a-z0-9])/g, (_, __, c) => c.toUpperCase());

function cmdNew(args) {
  const usage = "用法：node tools/rooms.mjs new <层>/<名字> --id <编号> --title <中文名> [--summary <一句话>]";
  const opt = (k) => {
    const i = args.indexOf(k);
    return i >= 0 ? args[i + 1] : undefined;
  };
  const spec = args.find((a, i) => !a.startsWith("--") && !args[i - 1]?.startsWith("--"));
  const id = opt("--id");
  const title = opt("--title");
  if (!spec?.includes("/") || !id || !title) throw new Fail(usage);
  const [layer, name] = spec.split("/");
  const summary = opt("--summary") ?? `${PLACEHOLDER}：一句话说明本房负责什么。`;
  const ws = load();
  if (!ws.cfg.layers.includes(layer))
    throw new Fail(`层 \`${layer}\` 不在 rooms.config.json 的 layers 里（现有：${ws.cfg.layers.join(", ")}）`);
  if (!NAME_RE.test(name)) throw new Fail(`房间名 \`${name}\` 请用小写字母开头、可带连字符，如 order-list`);
  if (ws.byName(name)) throw new Fail(`已经有叫 \`${name}\` 的房间了（房间名全仓唯一）`);
  if (!ID_RE.test(id)) throw new Fail(`房间编号 \`${id}\` 请用大写字母开头的短编号，如 F2、P1`);
  if (ws.rooms.some((r) => r.id === id)) throw new Fail(`房间编号 \`${id}\` 已被使用`);
  const dir = path.join(ROOT, ws.cfg.src, layer, name);
  if (fs.existsSync(dir)) throw new Fail(`${rel(dir)} 已存在`);
  const comp = pascal(name) + (layer === "pages" ? "Page" : "");
  fs.mkdirSync(dir, { recursive: true });
  const files = {
    "room.json": `${JSON.stringify(
      {
        id,
        title,
        summary,
        depends: [],
        division: {
          why: `${PLACEHOLDER}：为什么要单独拆成一间房`,
          owns: `${PLACEHOLDER}：这间房负责什么`,
          not_owns: `${PLACEHOLDER}：哪些事归相邻房间`,
        },
      },
      null,
      2,
    )}\n`,
    "ROOM.md": `# ${id} ${title}\n\n<!-- ${PLACEHOLDER}：按下面四段写完，然后删掉这一行 -->\n\n**一句话职责**：\n\n**流程**：输入 ──▶ 处理 ──▶ 输出\n\n**例子**：拿本项目的真实数据走一遍。\n\n**边界与雷区**：出错或遇到边界值时会怎样。\n`,
    "index.ts": `export { ${comp} } from "./${comp}";\n`,
    [`${comp}.tsx`]: `import styles from "./${comp}.module.css";\n\n/** ${id} ${title}。 */\nexport function ${comp}() {\n  return <section className={styles.root}>${title}：还没实现</section>;\n}\n`,
    [`${comp}.module.css`]: ".root {\n  padding: var(--space-4);\n}\n",
    [`${comp}.test.tsx`]: `import { render, screen } from "@testing-library/react";\nimport { expect, it } from "vitest";\nimport { ${comp} } from "./index";\n\nit("渲染出来", () => {\n  render(<${comp} />);\n  expect(screen.getByText(/还没实现/)).toBeTruthy();\n});\n`,
  };
  for (const [f, body] of Object.entries(files)) writeText(path.join(dir, f), body);
  cmdMap();
  const shown = rel(dir);
  console.log(`已创建 ${id} ${title}（${shown}）。接下来：`);
  console.log(`  1. 写 ${shown}/room.json 的 summary 和 division，写 ${shown}/ROOM.md（删掉「${PLACEHOLDER}」）`);
  console.log(`  2. 写组件；要用别的房间：import { … } from "@/<层>/<房间>"，并把房间名加进 depends`);
  console.log("  3. node tools/rooms.mjs lock   # 登记接口指纹");
  console.log("  4. node tools/rooms.mjs check");
}

const CLEAN_MAIN = `import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/tokens.css";
import "./styles/base.css";

// 下一步：node tools/rooms.mjs new app/root --id A1 --title 应用外壳，然后在这里渲染它
const root = document.getElementById("root");
if (!root) {
  throw new Error("index.html 里缺少 #root");
}
createRoot(root).render(
  <StrictMode>
    <p>开始建房间吧</p>
  </StrictMode>,
);
`;

function cmdInit(args) {
  const name = args.find((a) => !a.startsWith("--"));
  if (!name || !/^[a-z][a-z0-9-]*$/.test(name)) {
    throw new Fail("用法：node tools/rooms.mjs init <项目名> [--clean]   （--clean 删掉示例业务房间，保留 shared/ui）");
  }
  const pkgPath = path.join(ROOT, "package.json");
  writeText(pkgPath, read(pkgPath).replace(/"name"\s*:\s*"[^"]*"/, `"name": ${JSON.stringify(name)}`));
  const cfgPath = path.join(ROOT, "rooms.config.json");
  writeText(cfgPath, read(cfgPath).replace(/"project"\s*:\s*"[^"]*"/, `"project": ${JSON.stringify(name)}`));
  const html = path.join(ROOT, "index.html");
  if (isFile(html)) writeText(html, read(html).replace(/<title>.*<\/title>/, `<title>${name}</title>`));
  if (args.includes("--clean")) {
    for (const d of ["app/root", "pages/checkout", "features/pricing"]) {
      fs.rmSync(path.join(ROOT, "src", d), { recursive: true, force: true });
    }
    writeText(path.join(ROOT, "src", "main.tsx"), CLEAN_MAIN);
    fs.rmSync(path.join(ROOT, LOCK_FILE), { force: true });
    cmdLock(false);
  }
  cmdMap();
  console.log(`项目已命名为 \`${name}\`${args.includes("--clean") ? "，示例业务房间已删除（保留 shared/ui）" : ""}。`);
  console.log("下一步：node tools/rooms.mjs new features/<名字> --id F1 --title <中文名>");
}

// ───────────────────────── 入口 ─────────────────────────

export { findSecrets, forbiddenName, resolveSpec, stripJsonc };

function main(argv) {
  const [cmd, ...rest] = argv;
  try {
    if (cmd === "init") cmdInit(rest);
    else if (cmd === "new") cmdNew(rest);
    else if (cmd === "map") cmdMap();
    else if (cmd === "check") cmdCheck(!rest.includes("--no-git"));
    else if (cmd === "lock") cmdLock(rest.includes("--force"));
    else if (cmd === "gate") cmdGate(!rest.includes("--no-lint"));
    else if (cmd === "test") cmdTest(rest);
    else if (cmd === "hooks") cmdHooks();
    else if (cmd === "ci") cmdCi();
    else console.log(HELP.trim());
  } catch (e) {
    if (!(e instanceof Fail)) throw e;
    console.error(e.message);
    if (process.env.GITHUB_ACTIONS) console.log(`::error::${e.message.replace(/\r?\n/g, "%0A")}`);
    return 1;
  }
  return 0;
}

const samePath = (a, b) => (process.platform === "win32" ? a.toLowerCase() === b.toLowerCase() : a === b);
if (process.argv[1] && samePath(path.resolve(process.argv[1]), fileURLToPath(import.meta.url))) {
  process.exitCode = main(process.argv.slice(2));
}

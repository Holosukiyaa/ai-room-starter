// 回归测试：把模板复制到临时目录，故意违规，确认门禁拦得住。
// 运行：node --test tools/rooms.test.mjs（node tools/rooms.mjs ci 会自动跑）

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, test } from "node:test";
import { fileURLToPath } from "node:url";
import { findSecrets, forbiddenName } from "./rooms.mjs";

const TEMPLATE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const IGNORE = new Set([".git", "node_modules", "dist", ".vite", "coverage"]);
const CHECKOUT = "src/pages/checkout/CheckoutPage.tsx";
const PRICING = "src/features/pricing/pricing.ts";
const PRICING_CSS = "src/features/pricing/PriceSummary.module.css";

function copyTemplate(src, dst) {
  fs.mkdirSync(dst, { recursive: true });
  for (const e of fs.readdirSync(src, { withFileTypes: true })) {
    if (IGNORE.has(e.name)) continue;
    const from = path.join(src, e.name);
    const to = path.join(dst, e.name);
    if (e.isDirectory()) copyTemplate(from, to);
    else fs.copyFileSync(from, to);
  }
}

class Sandbox {
  constructor() {
    this.tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ai-room-web-test-"));
    this.dir = path.join(this.tmp, "proj");
    copyTemplate(TEMPLATE, this.dir);
    this.link = path.join(this.dir, "node_modules");
    fs.symlinkSync(fs.realpathSync(path.join(TEMPLATE, "node_modules")), this.link, "junction");
  }

  close() {
    // 必须先拆掉指向真实 node_modules 的链接，再删临时目录
    try {
      fs.unlinkSync(this.link);
    } catch {
      try {
        fs.rmdirSync(this.link);
      } catch {}
    }
    fs.rmSync(this.tmp, { recursive: true, force: true });
  }

  read(relPath) {
    return fs.readFileSync(path.join(this.dir, relPath), "utf8");
  }

  write(relPath, text) {
    const p = path.join(this.dir, relPath);
    fs.mkdirSync(path.dirname(p), { recursive: true });
    fs.writeFileSync(p, text.replace(/\r\n/g, "\n"), "utf8");
  }

  append(relPath, text) {
    this.write(relPath, this.read(relPath) + text);
  }

  replace(relPath, oldStr, newStr) {
    const text = this.read(relPath);
    assert.ok(text.includes(oldStr), `${relPath} 里找不到 ${oldStr}`);
    this.write(relPath, text.replace(oldStr, newStr));
  }

  rooms(...args) {
    return spawnSync(process.execPath, [path.join(this.dir, "tools", "rooms.mjs"), ...args], {
      cwd: this.dir,
      encoding: "utf8",
    });
  }

  check(...extra) {
    const r = this.rooms("check", "--no-git", ...extra);
    return { status: r.status, out: (r.stdout ?? "") + (r.stderr ?? "") };
  }

  git(...args) {
    const r = spawnSync("git", ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", ...args], {
      cwd: this.dir,
      encoding: "utf8",
    });
    assert.equal(r.status, 0, `git ${args.join(" ")} 失败：${r.stderr}`);
    return r.stdout ?? "";
  }

  gitRepo() {
    this.git("init", "-q");
    this.git("add", "-A");
    assert.equal(this.git("ls-files", "node_modules").trim(), "", "node_modules 不应被 git 追踪");
    this.git("commit", "-q", "-m", "init");
  }

  gate() {
    return this.rooms("gate", "--no-lint");
  }
}

function withSandbox(fn) {
  return (t) => {
    const s = new Sandbox();
    t.after(() => s.close());
    fn(s);
  };
}

function assertBlocked(s, needle) {
  const { status, out } = s.check();
  assert.notEqual(status, 0, `预期被阻断，实际通过了：\n${out}`);
  assert.ok(out.includes(needle), `预期包含「${needle}」，实际输出：\n${out}`);
}

function assertPasses(s) {
  const { status, out } = s.check();
  assert.equal(status, 0, `预期通过，实际失败：\n${out}`);
  assert.ok(out.includes("结论：通过"), out);
  return out;
}

describe("干净模板", () => {
  test(
    "默认模板 0 阻断 0 黄灯",
    withSandbox((s) => {
      const out = assertPasses(s);
      assert.ok(out.includes("0 条黄灯"), out);
    }),
  );
});

describe("边界与绕过口", () => {
  test(
    "经 @/ 别名深层导入内部文件会被拦",
    withSandbox((s) => {
      s.append(CHECKOUT, '\nimport { total as _t } from "@/features/pricing/pricing";\nvoid _t;\n');
      assertBlocked(s, "绕过大门");
    }),
  );

  test(
    "经相对路径深层导入内部文件会被拦",
    withSandbox((s) => {
      s.append(CHECKOUT, '\nimport { total as _t } from "../../features/pricing/pricing";\nvoid _t;\n');
      assertBlocked(s, "绕过大门");
    }),
  );

  test(
    "引用对方大门里没导出的名字会被拦",
    withSandbox((s) => {
      s.replace(
        CHECKOUT,
        'from "@/features/pricing";',
        'from "@/features/pricing";\nimport { nope } from "@/features/pricing";\nvoid nope;',
      );
      assertBlocked(s, "不是 [F1 计价] 的对外接口");
    }),
  );

  test(
    "动态路径 import() 会被拦",
    withSandbox((s) => {
      s.append(CHECKOUT, '\nconst p = "@/features/pricing";\nexport const load = () => import(p);\n');
      assertBlocked(s, "import() 只能写字面量路径");
    }),
  );

  test(
    "require() 会被拦",
    withSandbox((s) => {
      s.append(CHECKOUT, '\nconst _x = require("@/features/pricing");\nvoid _x;\n');
      assertBlocked(s, "不要用 require");
    }),
  );

  test(
    "import.meta.glob 跨出本房间会被拦（含数组写法）",
    withSandbox((s) => {
      s.append(CHECKOUT, '\nconst _a = import.meta.glob(["./*.ts", "../other/*.ts"]);\nvoid _a;\n');
      assertBlocked(s, "import.meta.glob 只能匹配本房间里的文件");
    }),
  );

  test(
    "命名空间动态下标和未导出属性会被拦，导出属性放行",
    withSandbox((s) => {
      s.append(CHECKOUT, '\nimport * as P from "@/features/pricing";\nconst _ok = P.total;\nvoid _ok;\n');
      assertPasses(s);
      s.append(
        CHECKOUT,
        '\nconst k = "total";\nconst _bad1 = P[k];\nconst _bad2 = P.secret;\nvoid _bad1;\nvoid _bad2;\n',
      );
      const { out } = s.check();
      assert.ok(out.includes("不要用 P[…] 动态访问"), out);
      assert.ok(out.includes("`P.secret` 不是 [F1 计价] 的对外接口"), out);
    }),
  );

  test(
    "前端房间里引入 Node 内置模块会被拦",
    withSandbox((s) => {
      s.append(PRICING, '\nimport fs from "node:fs";\nvoid fs;\n');
      assertBlocked(s, "Node 内置模块");
    }),
  );

  test(
    "房间外入口 src/main.tsx 绕过大门也会被拦",
    withSandbox((s) => {
      s.replace("src/main.tsx", 'from "@/app/root"', 'from "@/app/root/App"');
      assertBlocked(s, "绕过大门");
    }),
  );

  test(
    "大门 index.ts 写实现、export * 或 ./../ 绕出本房都会被拦",
    withSandbox((s) => {
      s.append("src/features/pricing/index.ts", '\nexport * from "./pricing";\nconst x = 1;\nvoid x;\n');
      const { out } = s.check();
      assert.ok(out.includes("不允许 export *"), out);
      assert.ok(out.includes("只放 export"), out);
    }),
  );

  test(
    "大门 index.ts 用 ./../ 跨房导出会被拦",
    withSandbox((s) => {
      s.append("src/features/pricing/index.ts", '\nexport { Button } from "./../../shared/ui/Button";\n');
      assertBlocked(s, "index.ts 只能导出本房间的文件");
    }),
  );
});

describe("分层、隔离层与循环依赖", () => {
  test(
    "反向依赖（含测试文件里反向引用）会被拦",
    withSandbox((s) => {
      s.append("src/shared/ui/ui.test.tsx", '\nimport { total } from "@/features/pricing";\nvoid total;\n');
      s.replace("src/shared/ui/room.json", '"depends": []', '"depends": ["pricing"]');
      assertBlocked(s, "反向依赖");
    }),
  );

  test(
    "隔离层（features）同层互相引用会被拦",
    withSandbox((s) => {
      assert.equal(s.rooms("new", "features/cart", "--id", "F2", "--title", "购物车").status, 0);
      s.append("src/features/cart/Cart.tsx", '\nimport { total } from "@/features/pricing";\nvoid total;\n');
      s.replace("src/features/cart/room.json", '"depends": []', '"depends": ["pricing"]');
      assertBlocked(s, "同层引用");
    }),
  );

  test(
    "用了别的房间但 depends 没声明会被拦",
    withSandbox((s) => {
      s.replace("src/pages/checkout/room.json", '["pricing", "ui"]', '["ui"]');
      assertBlocked(s, "depends 没写 `pricing`");
    }),
  );

  test(
    "非隔离层（shared）循环依赖会被拦",
    withSandbox((s) => {
      assert.equal(s.rooms("new", "shared/format", "--id", "S2", "--title", "格式化").status, 0);
      s.replace("src/shared/ui/room.json", '"depends": []', '"depends": ["format"]');
      s.replace("src/shared/format/room.json", '"depends": []', '"depends": ["ui"]');
      assertBlocked(s, "循环依赖");
    }),
  );
});

describe("前端样式与设计变量", () => {
  test(
    "房间里放普通 .css 会被拦",
    withSandbox((s) => {
      s.write("src/features/pricing/extra.css", ".x { display: block; }\n");
      assertBlocked(s, "房间里只用 CSS Modules");
    }),
  );

  test(
    "CSS 里的裸 hex / rgba 颜色会被拦",
    withSandbox((s) => {
      s.append(PRICING_CSS, "\n.bad { color: #ff0000; background: rgba(0, 0, 0, 0.2); }\n");
      const { status, out } = s.check();
      assert.notEqual(status, 0);
      assert.ok(out.includes("裸颜色值 #ff0000"), out);
      assert.ok(out.includes("裸颜色值 rgba("), out);
    }),
  );

  test(
    "TSX 里的颜色字面量（字符串和模板字符串）会被拦，5 位订单号不误报",
    withSandbox((s) => {
      s.append(PRICING, '\nconst _order = "#12345";\nvoid _order;\n');
      assertPasses(s);
      s.append(PRICING, '\nconst _c1 = "#ff0000";\nconst _c2 = `#0f0`;\nvoid _c1;\nvoid _c2;\n');
      const { status, out } = s.check();
      assert.notEqual(status, 0);
      assert.ok(out.includes('代码里写了颜色 "#ff0000"'), out);
      assert.ok(out.includes('代码里写了颜色 "#0f0"'), out);
    }),
  );

  test(
    "!important、:global 和不存在的设计变量会被拦",
    withSandbox((s) => {
      s.append(PRICING_CSS, "\n:global(.x) { color: var(--no-such-token) !important; }\n");
      const { status, out } = s.check();
      assert.notEqual(status, 0);
      assert.ok(out.includes("不要用 !important"), out);
      assert.ok(out.includes("不要写 :global"), out);
      assert.ok(out.includes("设计变量 --no-such-token 不存在"), out);
    }),
  );

  test(
    "CSS 跨房 @import（含 @/ 别名）和 composes 会被拦",
    withSandbox((s) => {
      s.append(
        PRICING_CSS,
        '\n@import "../../shared/ui/Button.module.css";\n@import "@/shared/ui/Card.module.css";\n.x { composes: card from "../../shared/ui/Card.module.css"; }\n',
      );
      const { status, out } = s.check();
      assert.notEqual(status, 0);
      assert.ok(out.includes("样式引用了房间以外的文件 ../../shared/ui/Button.module.css"), out);
      assert.ok(out.includes("样式引用了房间以外的文件 @/shared/ui/Card.module.css"), out);
      assert.ok(out.includes("样式引用了房间以外的文件 ../../shared/ui/Card.module.css"), out);
    }),
  );

  test(
    "CSS 固定 px 间距会出黄灯（不阻断）",
    withSandbox((s) => {
      s.append(PRICING_CSS, "\n.warn { padding: 12px; }\n");
      const out = assertPasses(s);
      assert.ok(out.includes("[黄灯]") && out.includes("写了固定数值"), out);
    }),
  );

  test(
    "裸渐变、裸阴影、魔法 z-index、100vw 会被拦，合规变量与基础值放行",
    withSandbox((s) => {
      s.append(
        PRICING_CSS,
        "\n.ok { box-shadow: var(--shadow-sm); z-index: var(--z-modal); }\n.ok2 { box-shadow: none; z-index: 1; max-width: 960px; }\n",
      );
      assertPasses(s);

      s.append(
        PRICING_CSS,
        "\n.bad { background: linear-gradient(90deg, var(--color-bg), var(--color-surface)); box-shadow: 0 20px 60px currentColor; z-index: 9999; width: 100vw; }\n",
      );
      const { status, out } = s.check();
      assert.notEqual(status, 0);
      assert.ok(out.includes("不要在组件样式里写渐变"), out);
      assert.ok(out.includes("裸 box-shadow"), out);
      assert.ok(out.includes("魔法 z-index: 9999"), out);
      assert.ok(out.includes("不要写 100vw"), out);
    }),
  );

  test(
    "写死大宽度 width > 400px 出黄灯，max-width 不误报",
    withSandbox((s) => {
      s.append(PRICING_CSS, "\n.wide { width: 720px; }\n");
      const out = assertPasses(s);
      assert.ok(out.includes("[黄灯]") && out.includes("写死了大宽度 width: 720px"), out);
    }),
  );

  test(
    "裸 outline: none 会被拦，配了 :focus-visible 后放行",
    withSandbox((s) => {
      s.append(PRICING_CSS, "\n.btn { outline: none; }\n");
      assertBlocked(s, "不要直接去掉 outline");

      s.append(PRICING_CSS, "\n.btn:focus-visible { border-color: var(--color-primary); }\n");
      assertPasses(s);
    }),
  );

  test(
    "<div onClick> 冒充按钮会被拦，配了 onKeyDown 或用 <button> 放行",
    withSandbox((s) => {
      s.append(
        "src/features/pricing/PriceSummary.tsx",
        "\nexport function _Bad() { return <div onClick={() => {}}>x</div>; }\n",
      );
      assertBlocked(s, "不要给 <div> 直接绑 onClick");

      s.replace(
        "src/features/pricing/PriceSummary.tsx",
        "<div onClick={() => {}}>x</div>",
        "<div onClick={() => {}} onKeyDown={() => {}}>x</div>",
      );
      assertPasses(s);
    }),
  );
});

describe("组件纪律与测试预算", () => {
  test(
    "业务房写和 shared/ui 同名的组件会出黄灯",
    withSandbox((s) => {
      s.write(
        "src/features/pricing/Button.tsx",
        "export function Button() { return <button type='button'>x</button>; }\n",
      );
      const out = assertPasses(s);
      assert.ok(out.includes("组件 Button 和 [S1 基础组件] 导出的同名"), out);
    }),
  );

  test(
    "超过 300 行的胖组件会出黄灯",
    withSandbox((s) => {
      const filler = Array.from({ length: 305 }, (_, i) => `const _l${i} = ${i};`).join("\n");
      s.append("src/features/pricing/PriceSummary.tsx", `\n${filler}\n`);
      const out = assertPasses(s);
      assert.ok(out.includes("组件太胖"), out);
    }),
  );

  test(
    "快照测试会被拦",
    withSandbox((s) => {
      s.append("src/features/pricing/pricing.test.tsx", '\nit("snap", () => { expect("a").toMatchSnapshot(); });\n');
      assertBlocked(s, "快照测试");
    }),
  );

  test(
    "测试行数超预算会被拦，写 test_ratio + 理由后放行",
    withSandbox((s) => {
      const bloat = Array.from({ length: 35 }, (_, i) => `it("t${i}", () => {\n  expect(1 + 1).toBe(2);\n});`).join(
        "\n",
      );
      s.append("src/features/pricing/pricing.test.tsx", `\n${bloat}\n`);
      assertBlocked(s, "超出预算");

      // 只写 test_ratio 不写理由也会被拦
      s.replace("src/features/pricing/room.json", '"depends": ["ui"]', '"depends": ["ui"],\n  "test_ratio": 3.0');
      assertBlocked(s, "必须写 test_ratio_reason");

      // 补上理由后通过
      s.replace(
        "src/features/pricing/room.json",
        '"test_ratio": 3.0',
        '"test_ratio": 3.0,\n  "test_ratio_reason": "测试多组折扣组合"',
      );
      assertPasses(s);
    }),
  );
});

describe("对外接口指纹", () => {
  test(
    "改函数体、注释或加未导出辅助函数不用动 ROOM.md",
    withSandbox((s) => {
      s.append(PRICING, "\n// 注释\nexport function _internal(x: number): number { return x + 1; }\n");
      assertPasses(s);
    }),
  );

  test(
    "改导出组件 Props 或函数签名会被拦，只往 ROOM.md 加空格骗不过 lock",
    withSandbox((s) => {
      s.replace("src/features/pricing/PriceSummary.tsx", "rate: number;", "rate: number;\n  currency?: string;");
      assertBlocked(s, "[F1 计价] 对外接口变了");

      // 只加空行/空格：docHash 去掉空白后没变，lock 拒绝登记
      s.append("src/features/pricing/ROOM.md", "\n   \n");
      assert.notEqual(s.rooms("lock").status, 0);

      // 认真更新说明再 lock 后通过
      s.append("src/features/pricing/ROOM.md", "\n支持可选币种显示。\n");
      assert.equal(s.rooms("lock").status, 0);
      assertPasses(s);
    }),
  );

  test(
    "签名引用到的本房未导出类型变了也会触发接口指纹",
    withSandbox((s) => {
      s.append(
        PRICING,
        "\ntype Breakdown = { subtotal: number };\nexport function breakdown(x: number): Breakdown { return { subtotal: x }; }\n",
      );
      s.replace("src/features/pricing/index.ts", "PricingError, total", "breakdown, PricingError, total");
      assert.equal(s.rooms("lock", "--force").status, 0);
      assert.equal(s.rooms("map").status, 0);
      assertPasses(s);

      s.replace(PRICING, "subtotal: number", "subtotal: string");
      assertBlocked(s, "[F1 计价] 对外接口变了");
    }),
  );
});

describe("依赖白名单", () => {
  test(
    "package.json 新加未登记的依赖会被拦",
    withSandbox((s) => {
      s.replace("package.json", '"react":', '"lodash": "^4.17.21",\n    "react":');
      assertBlocked(s, "依赖 lodash 没在 rooms.config.json 的 dependencies 登记用途");
    }),
  );
});

describe("暂存区门禁 gate", () => {
  test(
    "gate 只检查暂存区快照，不看工作区未暂存的改动",
    withSandbox((s) => {
      s.gitRepo();
      assert.equal(s.gate().status, 0);
      s.append(CHECKOUT, '\nimport { total as _t } from "@/features/pricing/pricing";\nvoid _t;\n');
      assert.equal(s.gate().status, 0); // 未暂存：不影响本次提交
      s.git("add", CHECKOUT);
      assert.notEqual(s.gate().status, 0); // 暂存后立即被拦
    }),
  );

  test(
    "MAP.md 过期时 gate 直接拦下，绝不偷偷 git add",
    withSandbox((s) => {
      s.gitRepo();
      s.replace("src/features/pricing/room.json", "并提供结算摘要卡片。", "并提供摘要卡片。");
      s.git("add", "-A");
      const r = s.gate();
      assert.notEqual(r.status, 0);
      assert.ok((r.stdout + r.stderr).includes("MAP.md 过期"), r.stdout + r.stderr);
      assert.ok(!s.git("diff", "--cached", "--name-only").includes("MAP.md"));
    }),
  );
});

describe("密钥扫描", () => {
  test(
    "暂存真 Key 或 .env.local 会被拦，.env.example 占位放行",
    withSandbox((s) => {
      s.gitRepo();
      s.write("notes.txt", `KEY=sk-${"Zq9Xw2Lm4Np6Rt8V".repeat(2)}\n`);
      s.git("add", "notes.txt");
      const r1 = s.gate();
      assert.notEqual(r1.status, 0);
      assert.ok((r1.stdout + r1.stderr).includes("疑似包含真实"));

      s.git("reset", "-q", "HEAD", "notes.txt");
      fs.rmSync(path.join(s.dir, "notes.txt"));
      s.write(".env.local", "SECRET=123\n");
      s.git("add", "-f", ".env.local");
      assert.notEqual(s.gate().status, 0);

      s.git("reset", "-q", "HEAD", ".env.local");
      fs.rmSync(path.join(s.dir, ".env.local"));
      s.write(".env.example", "VITE_API_KEY=sk-your-key-goes-here-0000\n");
      s.git("add", ".env.example");
      assert.equal(s.gate().status, 0);
    }),
  );

  test("常见 Key 格式和私密文件名检测", () => {
    assert.equal(findSecrets(`ghp_${"a1B2c3D4e5F6".repeat(3)}`).length, 1);
    assert.equal(findSecrets(`AKIA${"ABCD2345EFGH6789"}`).length, 1);
    assert.equal(findSecrets(`${"-".repeat(5)}BEGIN RSA PRIVATE KEY${"-".repeat(5)}`).length, 1);
    assert.equal(findSecrets("task-0123456789abcdefghijklmn").length, 0);
    assert.equal(forbiddenName(".env.local"), true);
    assert.equal(forbiddenName(".env.production.local"), true);
    assert.equal(forbiddenName("certs/server.pem"), true);
    assert.equal(forbiddenName(".env.example"), false);
  });
});

describe("按影响范围跑测试 test --dry-run", () => {
  test(
    "改动不同层只测受影响的房间",
    withSandbox((s) => {
      s.gitRepo();
      const dry = () => {
        const r = s.rooms("test", "--dry-run");
        assert.equal(r.status, 0, r.stderr);
        return r.stdout;
      };

      // 无改动
      assert.ok(dry().includes("不用跑测试"));

      // 改 shared/ui -> 影响全部 4 间房
      s.append("src/shared/ui/Button.tsx", "\n// touch\n");
      assert.ok(dry().includes("将测试：A1 P1 F1 S1"));
      s.git("checkout", "--", ".");

      // 改 features/pricing -> 影响 A1 P1 F1（不测 S1）
      s.append(PRICING, "\n// touch\n");
      assert.ok(dry().includes("将测试：A1 P1 F1"));
      s.git("checkout", "--", ".");

      // 改 pages/checkout -> 只测 A1 P1
      s.append(CHECKOUT, "\n// touch\n");
      assert.ok(dry().includes("将测试：A1 P1"));
      s.git("checkout", "--", ".");

      // 改 app/root -> 只测 A1
      s.append("src/app/root/App.tsx", "\n// touch\n");
      assert.ok(dry().includes("将测试：A1\n"));
      s.git("checkout", "--", ".");

      // 改文档 -> 不跑测试
      s.write("NOTES.md", "hi\n");
      assert.ok(dry().includes("不用跑测试"));
      fs.rmSync(path.join(s.dir, "NOTES.md"));

      // 改 tools/ -> 只跑 tools 回归
      s.append("tools/rooms.mjs", "\n// touch\n");
      assert.ok(dry().includes("将测试：tools"));
      s.git("checkout", "--", ".");

      // 改根配置 -> 跑全部
      s.append("package.json", "\n");
      assert.ok(dry().includes("跑全部：根配置 package.json 变了"));
    }),
  );
});

describe("脚手架 init --clean + new", () => {
  test(
    "清理示例并新建房间后，体检、类型、Biome、测试全过",
    withSandbox((s) => {
      assert.equal(s.rooms("init", "shop", "--clean").status, 0);
      const r = s.rooms("new", "features/cart", "--id", "F1", "--title", "购物车", "--summary", "管理购物车商品。");
      assert.equal(r.status, 0, r.stderr);
      s.replace("src/features/cart/room.json", "待填写：为什么要单独拆成一间房", "独立管理购物车状态");
      s.replace("src/features/cart/room.json", "待填写：这间房负责什么", "加购与小计");
      s.replace("src/features/cart/room.json", "待填写：哪些事归相邻房间", "支付归结算页");
      s.write(
        "src/features/cart/ROOM.md",
        "# F1 购物车\n\n**一句话职责**：管理购物车商品。\n\n**流程**：商品列表 ──▶ 渲染购物车 ──▶ 展示占位。\n\n**例子**：空购物车显示占位。\n\n**边界与雷区**：暂无外部状态。\n",
      );
      assert.equal(s.rooms("lock").status, 0);
      assertPasses(s);

      const tsc = spawnSync(process.execPath, [path.join(s.dir, "node_modules/typescript/bin/tsc"), "-p", "."], {
        cwd: s.dir,
        encoding: "utf8",
      });
      assert.equal(tsc.status, 0, tsc.stdout + tsc.stderr);

      const biome = spawnSync(
        process.execPath,
        [path.join(s.dir, "node_modules/@biomejs/biome/bin/biome"), "check", "."],
        { cwd: s.dir, encoding: "utf8" },
      );
      assert.equal(biome.status, 0, biome.stdout + biome.stderr);

      const vitest = spawnSync(process.execPath, [path.join(s.dir, "node_modules/vitest/vitest.mjs"), "run"], {
        cwd: s.dir,
        encoding: "utf8",
      });
      assert.equal(vitest.status, 0, vitest.stdout + vitest.stderr);
    }),
  );
});

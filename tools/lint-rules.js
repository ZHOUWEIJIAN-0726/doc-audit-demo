// 规则执行器：把 _rules/ 下所有 check(text) 跑到真实源码上。
//
// 为什么需要它：Worker 的权限模型只允许新增 _rules/ 与 tests/ 下的文件，
// 不能改 package.json。所以规则产出后必须由人接线到这里，
// 否则规则文件就只是躺在仓库里，永远不会拦截任何东西。

const fs = require("fs");
const path = require("path");

const ROOT = path.join(__dirname, "..");
const RULES_DIR = path.join(ROOT, "_rules");
const SCAN_DIR = path.join(ROOT, "src");

// 递归收集要扫描的源码文件
function listSourceFiles(dir) {
  if (!fs.existsSync(dir)) return [];
  const out = [];
  for (const name of fs.readdirSync(dir)) {
    const full = path.join(dir, name);
    const stat = fs.statSync(full);
    if (stat.isDirectory()) {
      out.push(...listSourceFiles(full));
    } else if (/\.(js|mjs|cjs)$/.test(name)) {
      out.push(full);
    }
  }
  return out;
}

// 递归加载规则：允许按领域分子目录（_rules/api/、_rules/finance/），
// 规则超过十几条之后不分目录就没法维护了
function listRuleFiles(dir) {
  const out = [];
  for (const name of fs.readdirSync(dir)) {
    const full = path.join(dir, name);
    if (fs.statSync(full).isDirectory()) {
      out.push(...listRuleFiles(full));
    } else if (name.endsWith(".js")) {
      out.push(full);
    }
  }
  return out;
}

// 加载规则：每个文件必须导出 check(text) -> string[]
function loadRules() {
  if (!fs.existsSync(RULES_DIR)) return [];
  const rules = [];
  for (const full of listRuleFiles(RULES_DIR)) {
    const mod = require(full);
    if (typeof mod.check !== "function") {
      // 规则接口不对属于配置错误，直接失败，不静默跳过
      throw new Error(`${path.relative(RULES_DIR, full)} 没有导出 check(text) 函数`);
    }
    rules.push({ name: path.relative(RULES_DIR, full).replace(/\.js$/, ""), check: mod.check });
  }
  return rules;
}

function main() {
  const rules = loadRules();
  if (rules.length === 0) {
    console.log("没有规则可执行（_rules/ 为空），跳过");
    return 0;
  }

  const files = listSourceFiles(SCAN_DIR);
  let violations = 0;

  for (const file of files) {
    const text = fs.readFileSync(file, "utf8");
    const rel = path.relative(ROOT, file).replace(/\\/g, "/");
    for (const rule of rules) {
      for (const msg of rule.check(text) || []) {
        console.error(`[${rule.name}] ${rel}: ${msg}`);
        violations += 1;
      }
    }
  }

  if (violations > 0) {
    console.error(`规则检查失败：共 ${violations} 处违规`);
    return 1;
  }
  console.log(`规则检查通过（${rules.length} 条规则，${files.length} 个文件）`);
  return 0;
}

process.exit(main());

// 零依赖的静态检查器：给消融流程提供一个「确定性、可重复」的因变量。
// 只用 Node 内置模块，CI 里不需要 npm install 任何包。
const fs = require("fs");            // 读文件
const path = require("path");        // 拼路径

const ROOT = path.join(__dirname, "..", "src"); // 只检查 src 目录
const problems = [];                              // 收集所有问题

// 递归遍历目录，遇到 .js 文件就检查
function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walk(full);                                 // 子目录继续递归
    } else if (entry.name.endsWith(".js")) {
      checkFile(full);                            // 只检查 js 源码
    }
  }
}

// 逐行检查三条规则：禁止制表符、禁止行尾空格、禁止 var
function checkFile(file) {
  const lines = fs.readFileSync(file, "utf8").split(/\r?\n/);
  lines.forEach((line, index) => {
    const where = `${path.relative(process.cwd(), file)}:${index + 1}`; // 报错定位
    if (line.includes("\t")) problems.push(`${where} 使用制表符`);
    if (/[ \t]+$/.test(line)) problems.push(`${where} 行尾有多余空格`);
    if (/^\s*var\s/.test(line)) problems.push(`${where} 使用 var，请改 const/let`);
  });
}

walk(ROOT);                                        // 开始扫描

if (problems.length > 0) {
  console.error(problems.join("\n"));              // 有问题就打印明细
  process.exit(1);                                 // 非 0 退出码 = 检查失败
}

console.log("lint ok");                            // 全绿

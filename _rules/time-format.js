// 时间格式规则：对外时间必须是 UTC+8 的 ISO 8601，带 +08:00 偏移，禁止 Z 结尾。
// source: docs/api/time.md
// 检查核心：.toISOString() 会永久输出 UTC + Z，若未链式转换为 +08:00 则判违规。
//
// source 这行的作用：半年后没人记得这条规则为什么存在，更不知道文档改了该不该同步改规则。
// 文档变更时用 grep "source: docs/api/time.md" 就能找到所有依赖它的规则。

// 去掉注释但保留换行，避免注释里的示例触发误报。
function stripComments(text) {
  let out = "";
  let i = 0;
  let quote = "";
  while (i < text.length) {
    const ch = text[i];
    const next = text[i + 1];
    if (quote) {
      out += ch;
      if (ch === "\\" && i + 1 < text.length) {
        out += text[i + 1];
        i += 2;
        continue;
      }
      if (ch === quote) quote = "";
      i += 1;
      continue;
    }
    if (ch === "\"" || ch === "'" || ch === "`") {
      quote = ch;
      out += ch;
      i += 1;
      continue;
    }
    if (ch === "/" && next === "/") {
      while (i < text.length && text[i] !== "\n") i += 1;
      continue;
    }
    if (ch === "/" && next === "*") {
      i += 2;
      while (i < text.length && !(text[i] === "*" && text[i + 1] === "/")) {
        if (text[i] === "\n") out += "\n";
        i += 1;
      }
      i += 2;
      continue;
    }
    out += ch;
    i += 1;
  }
  return out;
}

function lineOf(text, index) {
  let line = 1;
  for (let i = 0; i < index; i += 1) {
    if (text[i] === "\n") line += 1;
  }
  return line;
}

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// 取出调用所在语句（含后续以 . 开头的链式续行）。
function statementEnd(code, endIndex) {
  let end = endIndex;
  let depth = 0;
  while (end < code.length) {
    const ch = code[end];
    if (ch === "(" || ch === "[" || ch === "{") depth += 1;
    else if (ch === ")" || ch === "]" || ch === "}") {
      if (depth === 0) break;
      depth -= 1;
    } else if (ch === ";" && depth === 0) {
      return end + 1;
    } else if (ch === "\n" && depth === 0) {
      let j = end + 1;
      while (j < code.length && (code[j] === " " || code[j] === "\t")) j += 1;
      if (code[j] !== ".") return end + 1;
    }
    end += 1;
  }
  return end;
}

function hasGmt8Replace(fragment) {
  return /\.replace\s*\(/.test(fragment)
    && fragment.includes("+08:00")
    && /["'`/]Z["'`/]/.test(fragment);
}

function check(text) {
  if (typeof text !== "string") return [];
  const code = stripComments(text);
  const problems = [];
  const callPattern = /\.toISOString\s*\(\s*\)/g;
  let match;
  while ((match = callPattern.exec(code)) !== null) {
    const start = match.index;
    const callEnd = start + match[0].length;
    const end = statementEnd(code, callEnd);
    const statement = code.slice(start, end);
    if (hasGmt8Replace(statement)) continue;

    // 记录 `const iso = shifted.toISOString()` 形式，后续变量若做过 .replace 转换则不报。
    const lineStart = code.lastIndexOf("\n", start) + 1;
    const before = code.slice(lineStart, start);
    const assign = /(?:^|[^\w$.])(?:const|let|var)?\s*([A-Za-z_$][\w$]*)\s*=\s*[^=]*$/.exec(before);
    if (assign) {
      const name = escapeRegExp(assign[1]);
      const rest = code.slice(end);
      const convert = new RegExp(
        "\\b" + name + "\\s*\\.replace\\s*\\([^;]*\\+08:00[^;]*\\)"
      );
      if (convert.test(rest)) continue;
    }

    const line = lineOf(code, start);
    problems.push(
      `${line} 行: 直接使用 .toISOString() 输出 UTC/Z 时间，请先偏移到 UTC+8 并替换为 +08:00`
    );
  }
  return problems;
}

module.exports = { check };

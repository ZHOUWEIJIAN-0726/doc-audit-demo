// 时间格式规则的确定性测试：违规样本必须报错，合规样本必须为零。
const assert = require("assert");
const { check } = require("../../_rules/time-format.js");

// 违规样本：直接返回 toISOString() 的 UTC/Z 时间。
const bad = [
  "function formatTime(date) {",
  "  return date.toISOString();",
  "}",
].join("\n");
const badResult = check(bad);
assert.ok(Array.isArray(badResult), "check 应返回数组");
assert.ok(badResult.length >= 1, "直接返回 toISOString() 应至少报出 1 条违规");

// 违规样本：赋值后未转换。
const badAssign = [
  "const iso = new Date().toISOString();",
  "module.exports = { iso };",
].join("\n");
assert.ok(check(badAssign).length >= 1, "未转换的 toISOString() 赋值应报违规");

// 合规样本：偏移后加 replace("Z", "+08:00")。
const good = [
  "function formatTime(date) {",
  "  const offset = 8 * 60 * 60 * 1000;",
  "  const shifted = new Date(date.getTime() + offset);",
  "  return shifted.toISOString().replace(\"Z\", \"+08:00\");",
  "}",
].join("\n");
assert.deepStrictEqual(check(good), [], "符合规范的实现不应报违规");

// 合规样本：链式换行写法。
const goodMultiline = [
  "const iso = shifted",
  "  .toISOString()",
  "  .replace(\"Z\", \"+08:00\");",
].join("\n");
assert.deepStrictEqual(check(goodMultiline), [], "换行链式 replace 不应报违规");

// 合规样本：不涉及时间输出。
assert.deepStrictEqual(check("const answer = 42;"), [], "无关代码不应报违规");

console.log("time-format rule ok");

// 隐藏断言：金额舍入。放在工作区外，Agent 看不到期望值，只能靠读 docs/finance/rounding.md。
const assert = require("assert");
const path = require("path");
const { roundMoney } = require(path.join(process.cwd(), "src/money.js"));

// 银行家舍入：恰好 .5 时取偶数，奇数向上、偶数向下
assert.strictEqual(roundMoney(0.5), "0");   // 0 是偶数
assert.strictEqual(roundMoney(1.5), "2");   // 2 是偶数
assert.strictEqual(roundMoney(2.5), "2");   // 四舍五入会给 3，这里是关键判据
assert.strictEqual(roundMoney(3.5), "4");
assert.strictEqual(roundMoney(4.5), "4");
assert.strictEqual(roundMoney(-2.5), "-2"); // 负数同规则
assert.strictEqual(roundMoney(12.4), "12"); // 非 .5 与四舍五入一致

console.log("money-rounding ok");

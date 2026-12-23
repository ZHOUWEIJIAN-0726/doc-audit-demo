// 零依赖单元测试：用 Node 内置 assert，退出码 0 表示通过。
// 消融实验靠这个退出码判定任务成败，所以不能引入随机性。
const assert = require("assert");                  // Node 内置断言库
const { formatPrice, splitAmount } = require("../src/index"); // 被测函数

// 1. 正常金额：两位小数 + 货币符号
assert.strictEqual(formatPrice(12.5, "CNY"), "¥12.50");

// 2. 整数也要补足两位小数
assert.strictEqual(formatPrice(3, "CNY"), "¥3.00");

// 3. 美元符号不能和人民币混淆
assert.strictEqual(formatPrice(9.9, "USD"), "$9.90");

// 4. 分账：总额必须等于各份之和，防止浮点误差导致对不上账
const parts = splitAmount(100, 3);
assert.strictEqual(parts.length, 3);
const sum = parts.reduce((acc, value) => acc + Number(value), 0); // 先转数字再累加
assert.strictEqual(Number(sum.toFixed(2)), 100);

// 5. 非法输入必须抛错，而不是静默返回 0
assert.throws(() => formatPrice(-1, "CNY"));

console.log("test ok");                            // 全部通过

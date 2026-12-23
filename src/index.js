// 被测试与 lint 共同覆盖的示例源码，刻意保持简单，方便观察消融前后的通过率变化。

// 货币符号表：只保留流程演示需要的两种
const SYMBOLS = { CNY: "¥", USD: "$" };

/**
 * 把金额格式化成「符号 + 两位小数」
 * @param {number} amount 金额，必须为非负数
 * @param {string} currency 货币代码，默认人民币
 * @returns {string} 例如 ¥12.50
 */
function formatPrice(amount, currency = "CNY") {
  if (typeof amount !== "number" || Number.isNaN(amount) || amount < 0) {
    throw new Error("amount 必须是非负数字");       // 非法输入直接抛错
  }
  const symbol = SYMBOLS[currency];
  if (!symbol) {
    throw new Error("不支持的货币: " + currency);    // 未知货币也抛错
  }
  return symbol + amount.toFixed(2);               // 固定两位小数
}

/**
 * 把总额平均分成 n 份，余数补到最后一份，保证总和精确相等
 * @param {number} total 总额
 * @param {number} count 份数
 * @returns {string[]} 每份金额（字符串，保留两位小数）
 */
function splitAmount(total, count) {
  if (count <= 0) {
    throw new Error("count 必须大于 0");
  }
  const cents = Math.round(total * 100);           // 转成整数分，避开浮点误差
  const base = Math.floor(cents / count);          // 每份的整数分
  const remainder = cents - base * count;          // 除不尽的余数
  const parts = [];
  for (let i = 0; i < count; i += 1) {
    // 只有最后一份承接余数，其余均分
    const value = i === count - 1 ? base + remainder : base;
    parts.push((value / 100).toFixed(2));
  }
  return parts;
}

module.exports = { formatPrice, splitAmount };

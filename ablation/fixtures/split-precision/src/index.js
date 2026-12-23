// 【消融 fixture】这是「有缺陷」的版本，仅用于实验，不要合并回主干。
// 缺陷：splitAmount 直接用浮点除法均分，除不尽时精度丢失，三份加起来不等于总额。
// 正确做法（见 docs/adr/001-why.md）：先转整数分，余数补到最后一份。
const SYMBOLS = { CNY: "¥", USD: "$" };

function formatPrice(amount, currency = "CNY") {
  if (typeof amount !== "number" || Number.isNaN(amount) || amount < 0) {
    throw new Error("amount 必须是非负数字");
  }
  const symbol = SYMBOLS[currency];
  if (!symbol) {
    throw new Error("不支持的货币: " + currency);
  }
  return symbol + amount.toFixed(2);
}

// 有缺陷的实现：100 / 3 = 33.333... → 三次 toFixed(2) 得 33.33，合计 99.99
function splitAmount(total, count) {
  if (count <= 0) {
    throw new Error("count 必须大于 0");
  }
  const parts = [];
  for (let i = 0; i < count; i += 1) {
    parts.push((total / count).toFixed(2)); // 每次独立四舍五入，余数被丢掉
  }
  return parts;
}

module.exports = { formatPrice, splitAmount };
